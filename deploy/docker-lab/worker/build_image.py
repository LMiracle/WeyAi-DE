"""Windows entrypoint for the local, offline Docker image build (no WSL export)."""
import os
from pathlib import Path
import subprocess
import tempfile

IMAGE = 'weyai-de-lab-r1-worker:local'
HERE = Path(__file__).resolve().parent
DISTRO = ['wsl.exe', '-d', 'Ubuntu-22.04', '--exec']
DOCKER = ['docker', '--context', 'desktop-linux']


def linux(path):
    return subprocess.check_output(DISTRO + ['/usr/bin/wslpath', '-a', path.as_posix()], text=True).strip()


if __name__ == '__main__':
    scratch = Path(os.environ['LOCALAPPDATA']) / 'hermes/cache/scratch'
    scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='weyai-de-worker-', dir=scratch) as directory:
        tar = Path(directory) / 'runtime.tar'
        subprocess.run(DISTRO + ['/usr/bin/python3', '-IB', linux(HERE / 'build_rootfs.py'), linux(tar)], check=True)
        subprocess.run(DOCKER + ['image', 'import', '--platform', 'linux/amd64', tar.as_posix(), IMAGE], check=True)
    subprocess.run(DOCKER + ['image', 'inspect', IMAGE, '--format', '{{.Id}} {{.Os}}/{{.Architecture}}'], check=True)
