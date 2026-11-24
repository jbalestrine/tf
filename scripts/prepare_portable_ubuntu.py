"""Prepare the project-contained Ubuntu VM on a new host."""

import os
from pathlib import Path
import shutil
import subprocess
import sys


ROOT = Path(__file__).resolve().parent.parent
RUNTIME = ROOT / '.masterchief-runtime' / 'ubuntu'
VM_NAME = 'MasterChief Portable Ubuntu'
VM_FILE = RUNTIME / VM_NAME / f'{VM_NAME}.vbox'


def run(*command):
    print('Running:', ' '.join(map(str, command)), flush=True)
    subprocess.run(command, check=True)


def windows_vbox():
    program_files = os.environ.get('PROGRAMFILES')
    if not program_files:
        raise RuntimeError('PROGRAMFILES is not set.')
    return Path(program_files) / 'Oracle' / 'VirtualBox' / 'VBoxManage.exe'


def prepare():
    if not VM_FILE.is_file():
        return
    for name in ('ubuntu-test-ed25519', 'ubuntu-known-hosts'):
        if not (RUNTIME / name).is_file():
            raise RuntimeError(f'Missing portable Ubuntu credential: {name}')

    if sys.platform == 'win32':
        if not windows_vbox().is_file():
            winget = shutil.which('winget')
            if not winget:
                raise RuntimeError('Windows Package Manager (winget) is required to install VirtualBox.')
            run(winget, 'install', '--id', 'Oracle.VirtualBox', '--exact',
                '--silent', '--accept-package-agreements', '--accept-source-agreements')
            if not windows_vbox().is_file():
                raise RuntimeError('VirtualBox installation did not provide VBoxManage. Restart Windows and retry.')
        if not shutil.which('ssh.exe'):
            raise RuntimeError('Windows OpenSSH Client is required; enable the Windows OpenSSH Client feature.')
    elif sys.platform.startswith('linux'):
        release = Path('/etc/os-release').read_text(encoding='utf-8')
        if not any(line.strip() in ('ID=ubuntu', 'ID="ubuntu"') for line in release.splitlines()):
            raise RuntimeError('Automatic portable Ubuntu setup currently supports Ubuntu hosts only.')
        missing = []
        if not shutil.which('VBoxManage'):
            missing.append('virtualbox')
        if not shutil.which('ssh'):
            missing.append('openssh-client')
        if missing:
            sudo = [] if os.geteuid() == 0 else ['sudo']
            run(*sudo, 'apt-get', 'update')
            run(*sudo, 'apt-get', 'install', '-y', *missing)
            if not shutil.which('VBoxManage') or not shutil.which('ssh'):
                raise RuntimeError('VirtualBox or OpenSSH remains unavailable after installation.')
        (RUNTIME / 'ubuntu-test-ed25519').chmod(0o600)
    else:
        raise RuntimeError(f'Portable Ubuntu is not supported on {sys.platform}.')


if __name__ == '__main__':
    try:
        prepare()
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f'Portable Ubuntu setup failed: {exc}', file=sys.stderr)
        sys.exit(1)
