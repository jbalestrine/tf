import pytest

from scripts import prepare_portable_ubuntu as portable


def test_missing_portable_vm_does_not_change_legacy_setup(tmp_path, monkeypatch):
    monkeypatch.setattr(portable, 'VM_FILE', tmp_path / 'missing.vbox')
    monkeypatch.setattr(portable, 'run', lambda *args: pytest.fail('unexpected installation'))
    portable.prepare()


def test_windows_installs_virtualbox_when_missing(tmp_path, monkeypatch):
    vm = tmp_path / 'vm.vbox'
    vm.touch()
    for name in ('ubuntu-test-ed25519', 'ubuntu-known-hosts'):
        (tmp_path / name).touch()
    vbox = tmp_path / 'VBoxManage.exe'
    calls = []

    def run(*command):
        calls.append(command)
        vbox.touch()

    monkeypatch.setattr(portable, 'VM_FILE', vm)
    monkeypatch.setattr(portable, 'RUNTIME', tmp_path)
    monkeypatch.setattr(portable.sys, 'platform', 'win32')
    monkeypatch.setattr(portable, 'windows_vbox', lambda: vbox)
    monkeypatch.setattr(portable.shutil, 'which', lambda name: name)
    monkeypatch.setattr(portable, 'run', run)
    portable.prepare()
    assert calls == [('winget', 'install', '--id', 'Oracle.VirtualBox', '--exact',
                      '--silent', '--accept-package-agreements', '--accept-source-agreements')]


def test_ubuntu_installs_missing_host_tools_and_protects_key(tmp_path, monkeypatch):
    vm = tmp_path / 'vm.vbox'
    vm.touch()
    key = tmp_path / 'ubuntu-test-ed25519'
    key.touch()
    (tmp_path / 'ubuntu-known-hosts').touch()
    calls = []
    installed = False

    def run(*command):
        nonlocal installed
        calls.append(command)
        if 'install' in command:
            installed = True

    monkeypatch.setattr(portable, 'VM_FILE', vm)
    monkeypatch.setattr(portable, 'RUNTIME', tmp_path)
    monkeypatch.setattr(portable.sys, 'platform', 'linux')
    monkeypatch.setattr(portable.Path, 'read_text', lambda self, **kwargs: 'ID=ubuntu\n')
    monkeypatch.setattr(portable.os, 'geteuid', lambda: 1000, raising=False)
    monkeypatch.setattr(portable.shutil, 'which', lambda name: name if installed else None)
    monkeypatch.setattr(portable, 'run', run)
    portable.prepare()
    assert calls == [
        ('sudo', 'apt-get', 'update'),
        ('sudo', 'apt-get', 'install', '-y', 'virtualbox', 'openssh-client'),
    ]
