import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from urllib.parse import urlsplit

from flask import Blueprint, current_app, jsonify, request
from simple_websocket import ConnectionClosed, Server


ubuntu_desktop_bp = Blueprint('ubuntu_desktop', __name__)
_portable_vm_name = 'MasterChief Portable Ubuntu'
_legacy_vm_name = 'MasterChief Ubuntu Test'
_connections = threading.BoundedSemaphore(2)


def _portable_dir():
    return Path(__file__).resolve().parent.parent / '.masterchief-runtime' / 'ubuntu'


def _vm_name():
    return _portable_vm_name if _portable_vm_file().is_file() else _legacy_vm_name


def _credential_dir():
    if _vm_name() == _portable_vm_name:
        return _portable_dir()
    local_app_data = os.environ.get('LOCALAPPDATA')
    if not local_app_data:
        raise RuntimeError('LOCALAPPDATA is not available on the MasterChief server.')
    return Path(local_app_data) / 'MasterChief' / 'ubuntu-test'


def _vbox():
    if sys.platform != 'win32':
        executable = shutil.which('VBoxManage')
        if not executable:
            raise RuntimeError('VBoxManage is not installed or is not on PATH.')
        return executable
    program_files = os.environ.get('PROGRAMFILES')
    if not program_files:
        raise RuntimeError('This desktop requires VirtualBox on a Windows MasterChief server.')
    return str(Path(program_files) / 'Oracle' / 'VirtualBox' / 'VBoxManage.exe')


def _portable_vm_file():
    return _portable_dir() / _portable_vm_name / f'{_portable_vm_name}.vbox'


def _ensure_portable_vm():
    vm_file = _portable_vm_file()
    if not vm_file.is_file():
        return
    options = dict(capture_output=True, text=True, check=True, timeout=30,
                   creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    result = subprocess.run([_vbox(), 'list', 'vms'], **options)
    if not any(line.startswith(f'"{_portable_vm_name}" ') for line in result.stdout.splitlines()):
        subprocess.run([_vbox(), 'registervm', str(vm_file)], **options)
        return
    result = subprocess.run([_vbox(), 'showvminfo', _portable_vm_name, '--machinereadable'], **options)
    for line in result.stdout.splitlines():
        if line.startswith('CfgFile='):
            try:
                configured_path = Path(json.loads(line.partition('=')[2]))
            except (ValueError, TypeError) as exc:
                raise RuntimeError('VirtualBox reported an invalid portable VM path.') from exc
            if configured_path.resolve() != vm_file.resolve():
                raise RuntimeError('A different portable Ubuntu VM is already registered on this host.')
            return
    raise RuntimeError('VirtualBox did not report the portable VM configuration path.')


def _vm_command(*args):
    _ensure_portable_vm()
    return subprocess.run([_vbox(), *args], capture_output=True, text=True,
                          check=True, timeout=30, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


def _vm_state():
    result = _vm_command('showvminfo', _vm_name(), '--machinereadable')
    for line in result.stdout.splitlines():
        if line.startswith('VMState='):
            return line.split('=', 1)[1].strip('"')
    raise RuntimeError('VirtualBox did not report the test VM state.')


def _ssh_base():
    credentials = _credential_dir()
    key = credentials / 'ubuntu-test-ed25519'
    known_hosts = credentials / 'ubuntu-known-hosts'
    if not key.is_file() or not known_hosts.is_file():
        raise RuntimeError('Ubuntu test VM SSH credentials are not configured on this server.')
    ssh = 'ssh.exe' if sys.platform == 'win32' else 'ssh'
    return [ssh, '-i', str(key), '-p', '22242',
            '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10',
            '-o', 'StrictHostKeyChecking=yes', '-o', f'UserKnownHostsFile={known_hosts}']


def _ssh_command():
    return [*_ssh_base(), '-W', '127.0.0.1:5901', 'ubuntu@127.0.0.1']


def _source_command(*args):
    command = [*_ssh_base(), 'ubuntu@127.0.0.1',
               'sudo', '-n', '/usr/local/sbin/ubuntu-masterchief-source', *args]
    return subprocess.run(command, capture_output=True, text=True, timeout=100, check=True,
                          creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


def _same_origin():
    source = request.headers.get('Origin', '')
    try:
        parsed = urlsplit(source)
    except ValueError:
        return False
    return (parsed.scheme == request.scheme and parsed.netloc.casefold() == request.host.casefold()
            and not parsed.path and not parsed.query and not parsed.fragment)


def _custom_vnc_target():
    host = request.args.get('host', '').strip()
    port_text = request.args.get('port', '5900')
    if not host or len(host) > 253 or any(char.isspace() for char in host):
        raise ValueError('Enter a valid VNC host name or IP address.')
    if not re.fullmatch(r'\d{1,5}', port_text):
        raise ValueError('Enter a VNC port between 1 and 65535.')
    port = int(port_text)
    if not 1 <= port <= 65535:
        raise ValueError('Enter a VNC port between 1 and 65535.')
    try:
        ipaddress.ip_address(host)
    except ValueError:
        labels = host.rstrip('.').split('.')
        label_pattern = r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?'
        if not all(re.fullmatch(label_pattern, label) for label in labels):
            raise ValueError('Enter a valid VNC host name or IP address.')
    return host, port


def _read_vnc_banner(connection):
    banner = bytearray()
    while len(banner) < 12:
        chunk = connection.recv(12 - len(banner))
        if not chunk:
            raise RuntimeError('The remote server closed before starting VNC.')
        banner.extend(chunk)
    banner = bytes(banner)
    if (not banner.startswith(b'RFB ') or len(banner) != 12
            or not banner[4:7].isdigit() or banner[7:8] != b'.'
            or not banner[8:11].isdigit() or banner[11:] != b'\n'):
        raise RuntimeError('The remote server did not identify itself as a VNC server.')
    return banner


@ubuntu_desktop_bp.before_request
def _require_admin():
    guard = current_app.config.get(
        'SCM_ADMIN_POST_GUARD' if request.method == 'POST' else 'SCM_ADMIN_GET_GUARD'
    )
    if guard is None:
        return jsonify(ok=False, error='Desktop authorization is not configured.'), 503
    return guard()


@ubuntu_desktop_bp.get('/api/ubuntu-desktop/status')
def status():
    try:
        return jsonify(ok=True, state=_vm_state())
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        current_app.logger.warning('Unable to inspect Ubuntu test VM: %s', exc)
        return jsonify(ok=False, error=f'Unable to inspect the Ubuntu test VM: {exc}'), 503


@ubuntu_desktop_bp.post('/api/ubuntu-desktop/start')
def start():
    try:
        state = _vm_state()
        if state == 'running':
            return jsonify(ok=True, message='Ubuntu test VM is already running.')
        if state not in ('poweroff', 'saved', 'aborted'):
            return jsonify(ok=False, error=f'Cannot start the VM while its state is {state}.'), 409
        _vm_command('startvm', _vm_name(), '--type', 'headless')
        return jsonify(ok=True, message='Ubuntu is starting. Wait for the desktop, then connect.')
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        current_app.logger.warning('Unable to start Ubuntu test VM: %s', exc)
        return jsonify(ok=False, error=f'Unable to start the Ubuntu test VM: {exc}'), 503


@ubuntu_desktop_bp.get('/api/ubuntu-desktop/source')
def source_status():
    try:
        result = _source_command('status')
        data = dict(line.split('=', 1) for line in result.stdout.splitlines() if '=' in line)
        if data.get('source') not in ('pypi', 'github', 'stopped', 'conflict'):
            raise RuntimeError('The guest did not report a valid app source.')
        return jsonify(ok=True, source=data['source'], github_commit=data.get('github_commit'))
    except subprocess.CalledProcessError as exc:
        message = (exc.stderr or exc.stdout or 'The Ubuntu source check failed.').strip()
        current_app.logger.warning('Unable to inspect Ubuntu app source: %s', message)
        return jsonify(ok=False, error=f'Unable to inspect Ubuntu app source: {message}'), 503
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        current_app.logger.warning('Unable to inspect Ubuntu app source: %s', exc)
        return jsonify(ok=False, error=f'Unable to inspect Ubuntu app source: {exc}'), 503


@ubuntu_desktop_bp.post('/api/ubuntu-desktop/source')
def switch_source():
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or data.get('source') not in ('pypi', 'github') or data.get('confirm') is not True:
        return jsonify(ok=False, error='Choose and confirm the Ubuntu app source.'), 400
    try:
        result = _source_command('switch', data['source'])
        return jsonify(ok=True, message=result.stdout.strip(), source=data['source'])
    except subprocess.CalledProcessError as exc:
        message = (exc.stderr or exc.stdout or 'The guest source switch failed.').strip()
        current_app.logger.warning('Ubuntu source switch failed: %s', message)
        return jsonify(ok=False, error=message), 503
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        current_app.logger.warning('Ubuntu source switch failed: %s', exc)
        return jsonify(ok=False, error=f'Ubuntu source switch failed: {exc}'), 503


@ubuntu_desktop_bp.route('/api/ubuntu-desktop/socket', websocket=True)
def desktop_socket():
    if not _same_origin():
        return jsonify(ok=False, error='Desktop connection must originate from this MasterChief page.'), 403
    if not _connections.acquire(blocking=False):
        return jsonify(ok=False, error='Desktop connection limit reached.'), 429
    process = None
    ws = None
    try:
        if _vm_state() != 'running':
            return jsonify(ok=False, error='Start the Ubuntu test VM before connecting.'), 409
        command = _ssh_command()
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, bufsize=0,
                                   creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        ws = Server.accept(request.environ, ping_interval=25, max_message_size=1024 * 1024)
        logger = current_app.logger

        def copy_output():
            try:
                while True:
                    data = os.read(process.stdout.fileno(), 65536)
                    if not data:
                        break
                    ws.send(data)
            except (OSError, ConnectionClosed):
                pass
            finally:
                try:
                    ws.close()
                except (OSError, ConnectionClosed):
                    pass

        def log_errors():
            for line in iter(process.stderr.readline, b''):
                logger.warning('Ubuntu desktop SSH: %s', line.decode('utf-8', errors='replace').rstrip())

        threading.Thread(target=copy_output, daemon=True).start()
        threading.Thread(target=log_errors, daemon=True).start()
        deadline = time.monotonic() + 1800
        while time.monotonic() < deadline:
            data = ws.receive(timeout=1)
            if data is not None:
                if not isinstance(data, bytes):
                    break
                process.stdin.write(data)
            if process.poll() is not None:
                break
    except (OSError, RuntimeError, subprocess.SubprocessError, ConnectionClosed) as exc:
        current_app.logger.warning('Ubuntu desktop connection ended: %s', exc)
        if ws is None:
            return jsonify(ok=False, error=f'Unable to connect to the Ubuntu desktop: {exc}'), 503
    finally:
        if ws is not None:
            try:
                ws.close()
            except (OSError, ConnectionClosed):
                pass
        if process is not None:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            for stream in (process.stdin, process.stdout, process.stderr):
                if stream is not None:
                    stream.close()
        _connections.release()
    return ''


@ubuntu_desktop_bp.route('/api/ubuntu-desktop/custom-socket', websocket=True)
def custom_desktop_socket():
    if not _same_origin():
        return jsonify(ok=False, error='Desktop connection must originate from this MasterChief page.'), 403
    try:
        host, port = _custom_vnc_target()
    except ValueError as exc:
        return jsonify(ok=False, error=str(exc)), 400
    if not _connections.acquire(blocking=False):
        return jsonify(ok=False, error='Desktop connection limit reached.'), 429

    upstream = None
    ws = None
    stop_output = threading.Event()
    try:
        upstream = socket.create_connection((host, port), timeout=10)
        upstream.settimeout(10)
        banner = _read_vnc_banner(upstream)
        ws = Server.accept(request.environ, ping_interval=25, max_message_size=1024 * 1024)
        ws.send(banner)
        upstream.settimeout(1)
        logger = current_app.logger

        def copy_output():
            try:
                while not stop_output.is_set():
                    try:
                        data = upstream.recv(65536)
                    except socket.timeout:
                        continue
                    if not data:
                        break
                    ws.send(data)
            except (OSError, ConnectionClosed):
                pass
            finally:
                stop_output.set()
                try:
                    ws.close()
                except (OSError, ConnectionClosed):
                    pass

        threading.Thread(target=copy_output, daemon=True).start()
        deadline = time.monotonic() + 1800
        while time.monotonic() < deadline and not stop_output.is_set():
            data = ws.receive(timeout=1)
            if data is not None:
                if not isinstance(data, bytes):
                    break
                upstream.sendall(data)
    except (OSError, RuntimeError, ConnectionClosed) as exc:
        current_app.logger.warning('Custom VNC connection ended for %s:%s: %s', host, port, exc)
        if ws is None:
            return jsonify(ok=False, error=f'Unable to connect to the custom VNC server: {exc}'), 502
    finally:
        stop_output.set()
        if ws is not None:
            try:
                ws.close()
            except (OSError, ConnectionClosed):
                pass
        if upstream is not None:
            try:
                upstream.close()
            finally:
                _connections.release()
        else:
            _connections.release()
    return ''
