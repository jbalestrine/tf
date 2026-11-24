import json
import subprocess
import threading

import pytest
from flask import Flask, jsonify

from blueprints import ubuntu_desktop as desktop


@pytest.fixture
def client(monkeypatch):
    app = Flask(__name__)
    app.config['TESTING'] = True
    app.config['SCM_ADMIN_GET_GUARD'] = lambda: None
    app.config['SCM_ADMIN_POST_GUARD'] = lambda: None
    app.register_blueprint(desktop.ubuntu_desktop_bp)
    monkeypatch.setattr(desktop, '_vm_state', lambda: 'running')
    monkeypatch.setattr(desktop, '_vm_name', lambda: 'MasterChief Ubuntu Test')
    return app.test_client()


def test_status_and_start_use_fixed_vm(client, monkeypatch):
    calls = []
    monkeypatch.setattr(desktop, '_vm_state', lambda: 'poweroff')
    monkeypatch.setattr(desktop, '_vm_command', lambda *args: calls.append(args))
    assert client.get('/api/ubuntu-desktop/status').json['state'] == 'poweroff'
    assert client.post('/api/ubuntu-desktop/start').status_code == 200
    assert calls == [('startvm', 'MasterChief Ubuntu Test', '--type', 'headless')]
    monkeypatch.setattr(desktop, '_vm_state', lambda: 'paused')
    assert client.post('/api/ubuntu-desktop/start').status_code == 409


def test_admin_denials_and_virtualbox_errors_are_visible(client, monkeypatch):
    client.application.config['SCM_ADMIN_GET_GUARD'] = lambda: (jsonify(error='denied'), 403)
    client.application.config['SCM_ADMIN_POST_GUARD'] = lambda: (jsonify(error='denied'), 403)
    assert client.get('/api/ubuntu-desktop/status').status_code == 403
    assert client.post('/api/ubuntu-desktop/start').status_code == 403
    client.application.config['SCM_ADMIN_GET_GUARD'] = lambda: None
    def failed():
        raise subprocess.TimeoutExpired('VBoxManage', 30)
    monkeypatch.setattr(desktop, '_vm_state', failed)
    assert client.get('/api/ubuntu-desktop/status').status_code == 503


def test_websocket_requires_correct_origin_and_admin(client):
    url = 'ws://localhost/api/ubuntu-desktop/socket'
    assert client.get(url, headers={'Origin': 'http://example.com'}).status_code == 403
    assert client.get(url, headers={'Origin': 'https://localhost'}).status_code == 403
    assert client.get(url, headers={'Origin': 'http://[invalid'}).status_code == 403
    assert client.get(url).status_code == 403
    client.application.config['SCM_ADMIN_GET_GUARD'] = lambda: (jsonify(error='denied'), 403)
    assert client.get(url, headers={'Origin': 'http://localhost'}).status_code == 403


def test_custom_vnc_socket_validates_target_and_origin(client, monkeypatch):
    calls = []
    monkeypatch.setattr(desktop.socket, 'create_connection', lambda *args, **kwargs: calls.append(args))
    wrong_origin = client.get(
        'ws://localhost/api/ubuntu-desktop/custom-socket?host=desktop.example&port=5900',
        headers={'Origin': 'http://example.com'},
    )
    assert wrong_origin.status_code == 403
    monkeypatch.setattr(desktop, '_same_origin', lambda: True)
    origin = {'Origin': 'http://localhost'}
    invalid_host = client.get(
        'ws://localhost/api/ubuntu-desktop/custom-socket?host=bad%2Fhost&port=5900',
        headers=origin,
    )
    invalid_port = client.get(
        'ws://localhost/api/ubuntu-desktop/custom-socket?host=desktop.example&port=65536',
        headers=origin,
    )
    assert invalid_host.status_code == invalid_port.status_code == 400
    assert calls == []


def test_custom_vnc_socket_proxies_only_vnc_banner_and_client_data(client, monkeypatch):
    class Closed(Exception):
        pass

    class FakeConnection:
        def __init__(self):
            self.received = [b'RFB 003.008\n']
            self.sent = []
            self.client_data = threading.Event()

        def settimeout(self, timeout):
            pass

        def recv(self, size):
            if self.received:
                return self.received.pop(0)
            self.client_data.wait(timeout=2)
            return b''

        def sendall(self, data):
            self.sent.append(data)
            self.client_data.set()

        def close(self):
            pass

    class FakeWebSocket:
        def __init__(self):
            self.sent = []
            self.received = False

        def send(self, data):
            self.sent.append(data)

        def receive(self, timeout=None):
            if not self.received:
                self.received = True
                return b'client-to-vnc'
            raise Closed()

        def close(self):
            pass

    connection = FakeConnection()
    websocket = FakeWebSocket()
    monkeypatch.setattr(desktop.socket, 'create_connection', lambda address, timeout: connection)
    monkeypatch.setattr(desktop.Server, 'accept', lambda *args, **kwargs: websocket)
    monkeypatch.setattr(desktop, 'ConnectionClosed', Closed)
    monkeypatch.setattr(desktop, '_same_origin', lambda: True)
    response = client.get(
        'ws://localhost/api/ubuntu-desktop/custom-socket?host=desktop.example&port=5901',
        headers={'Origin': 'http://localhost'},
    )
    assert response.status_code == 200
    assert connection.sent == [b'client-to-vnc']
    assert websocket.sent[0] == b'RFB 003.008\n'


def test_custom_vnc_socket_rejects_non_vnc_servers(client, monkeypatch):
    class FakeConnection:
        closed = False

        def settimeout(self, timeout):
            pass

        def recv(self, size):
            return b'HTTP/1.1 200'

        def close(self):
            self.closed = True

    connection = FakeConnection()
    monkeypatch.setattr(desktop.socket, 'create_connection', lambda *args, **kwargs: connection)
    monkeypatch.setattr(desktop, '_same_origin', lambda: True)
    response = client.get(
        'ws://localhost/api/ubuntu-desktop/custom-socket?host=desktop.example&port=5900',
        headers={'Origin': 'http://localhost'},
    )
    assert response.status_code == 502
    assert 'did not identify itself as a VNC server' in response.json['error']
    assert connection.closed


def test_ssh_is_fixed_to_local_guest_vnc(tmp_path, monkeypatch):
    (tmp_path / 'ubuntu-test-ed25519').touch()
    (tmp_path / 'ubuntu-known-hosts').touch()
    monkeypatch.setattr(desktop, '_credential_dir', lambda: tmp_path)
    command = desktop._ssh_command()
    assert command[-3:] == ['-W', '127.0.0.1:5901', 'ubuntu@127.0.0.1']
    assert 'StrictHostKeyChecking=yes' in command
    (tmp_path / 'ubuntu-known-hosts').unlink()
    with pytest.raises(RuntimeError, match='credentials'):
        desktop._ssh_command()


def test_portable_vm_uses_project_credentials_and_linux_commands(tmp_path, monkeypatch):
    vm_name = 'MasterChief Portable Ubuntu'
    vm_dir = tmp_path / vm_name
    vm_dir.mkdir()
    (vm_dir / f'{vm_name}.vbox').touch()
    (tmp_path / 'ubuntu-test-ed25519').touch()
    (tmp_path / 'ubuntu-known-hosts').touch()
    monkeypatch.setattr(desktop, '_portable_dir', lambda: tmp_path)
    monkeypatch.setattr(desktop.sys, 'platform', 'linux')
    monkeypatch.setattr(desktop.shutil, 'which', lambda executable: '/usr/bin/VBoxManage')
    assert desktop._vm_name() == vm_name
    assert desktop._credential_dir() == tmp_path
    assert desktop._vbox() == '/usr/bin/VBoxManage'
    assert desktop._ssh_base()[0] == 'ssh'


def test_portable_vm_registers_copy_and_rejects_different_vm(tmp_path, monkeypatch):
    vm_name = 'MasterChief Portable Ubuntu'
    vm_dir = tmp_path / vm_name
    vm_dir.mkdir()
    vm_file = vm_dir / f'{vm_name}.vbox'
    vm_file.touch()
    monkeypatch.setattr(desktop, '_portable_dir', lambda: tmp_path)
    monkeypatch.setattr(desktop, '_vbox', lambda: 'VBoxManage')
    commands = []

    def run(command, **kwargs):
        commands.append(command)
        return subprocess.CompletedProcess(command, 0, '', '')

    monkeypatch.setattr(desktop.subprocess, 'run', run)
    desktop._ensure_portable_vm()
    assert commands[-1] == ['VBoxManage', 'registervm', str(vm_file)]

    def different_vm(command, **kwargs):
        if command[1:3] == ['list', 'vms']:
            return subprocess.CompletedProcess(command, 0, f'"{vm_name}" {{uuid}}\n', '')
        return subprocess.CompletedProcess(command, 0, 'CfgFile=' + json.dumps(str(tmp_path / 'other.vbox')), '')

    monkeypatch.setattr(desktop.subprocess, 'run', different_vm)
    with pytest.raises(RuntimeError, match='different portable Ubuntu VM'):
        desktop._ensure_portable_vm()


def test_source_switch_validates_and_runs_only_fixed_commands(client, monkeypatch):
    calls = []
    def fake(*args):
        calls.append(args)
        if args == ('status',):
            return subprocess.CompletedProcess(args, 0, 'source=pypi\ngithub_commit=abc123\n', '')
        return subprocess.CompletedProcess(args, 0, 'Running github.', '')
    monkeypatch.setattr(desktop, '_source_command', fake)
    assert client.get('/api/ubuntu-desktop/source').json == {
        'ok': True, 'source': 'pypi', 'github_commit': 'abc123'
    }
    assert client.post('/api/ubuntu-desktop/source', json={'source': 'github'}).status_code == 400
    assert client.post('/api/ubuntu-desktop/source', json={'source': 'other', 'confirm': True}).status_code == 400
    response = client.post('/api/ubuntu-desktop/source', json={'source': 'github', 'confirm': True})
    assert response.status_code == 200 and response.json['source'] == 'github'
    assert calls == [('status',), ('switch', 'github')]
    client.application.config['SCM_ADMIN_POST_GUARD'] = lambda: (jsonify(error='denied'), 403)
    assert client.post('/api/ubuntu-desktop/source', json={'source': 'pypi', 'confirm': True}).status_code == 403


def test_source_switch_surfaces_guest_failure(client, monkeypatch):
    def failed(*args):
        raise subprocess.CalledProcessError(1, args, stderr='Switch failed; previous app restored.')
    monkeypatch.setattr(desktop, '_source_command', failed)
    status = client.get('/api/ubuntu-desktop/source')
    assert status.status_code == 503
    assert 'previous app restored' in status.json['error']
    response = client.post('/api/ubuntu-desktop/source', json={'source': 'github', 'confirm': True})
    assert response.status_code == 503
    assert 'previous app restored' in response.json['error']
