"""Verify the local snapshot before starting WSL. This is not a publisher signature."""
import hashlib
import json
import re
import sys
from pathlib import Path, PurePosixPath


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def check(root, files):
    if not isinstance(files, dict) or not files:
        raise ValueError('NO_FILES')
    root = root.resolve(strict=True)
    for name, expected in files.items():
        rel = PurePosixPath(name)
        if (rel.as_posix() != name or not rel.parts or rel.is_absolute() or '..' in rel.parts
                or ':' in name or chr(92) in name or not re.fullmatch('[0-9a-f]{64}', expected)):
            raise ValueError('INVALID_MEMBER')
        path = root / name
        if not path.is_file() or path.resolve() != path or digest(path) != expected:
            raise ValueError('MISSING_OR_CHANGED: ' + name)


def main():
    root = Path(__file__).resolve().parent
    try:
        raw = (root / 'manifest.json').read_bytes()
        if hashlib.sha256(raw).hexdigest() != sys.argv[1]:
            raise ValueError('MANIFEST_CHANGED')
        files = json.loads(raw)['files']
        check(root, files)
        for path in root.rglob('*'):
            name = path.relative_to(root).as_posix()
            # A previous completed run may keep its receipt, but never permit executable extras.
            if (path.is_file() and not path.is_symlink() and path.resolve()==path and
                    re.fullmatch(r'qa/validation/(pilot-v1|team-v02)/evidence/[a-f0-9]{16}/(?:receipt|attempt-[1-4])[.]json', name)):
                continue
            if path.is_symlink() or (path.is_file() and name not in files and name not in {'Start.cmd','manifest.json'}):
                raise ValueError('UNEXPECTED_FILE')
        print('Pilot files verified. Choose a trial mode.', flush=True)
        return 0
    except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
        print('Pilot package check failed:', str(exc) if type(exc) is ValueError else type(exc).__name__)
        return 2

if __name__ == '__main__':
    sys.exit(main())