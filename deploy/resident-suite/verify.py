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
            if path.is_symlink() or path.resolve()!=path:raise ValueError('UNEXPECTED_LINK')
            if name in {'.de-local/resident/employee/profile/'+k+'.md' for k in ('MEMORY','SOUL','AGENT','RULES')} or name.startswith('.de-local/resident/employee/files/'):
                if path.is_file() and path.stat().st_nlink!=1:raise ValueError('UNEXPECTED_LINK')
                continue
            if name.startswith('.de-local/resident/') and path.suffix in ('','.sqlite','.sqlite-journal','.csv','.pk8','.json','.spki','.lock','.pem','.der'):
                continue
            team='de-server/resident/team_menu.py' in files
            if team and name=='.de-local/team/instance.json':continue
            if path.is_file() and name not in files and name not in {'Start-v1.3.cmd' if team else 'Start-v1.2.cmd','manifest.json'}:
                raise ValueError('UNEXPECTED_FILE')
        print('Resident v1.3 verified.' if 'de-server/resident/team_menu.py' in files else 'Resident v1.2 verified.',flush=True)
        return 0
    except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
        print('Pilot package check failed:', str(exc) if type(exc) is ValueError else type(exc).__name__)
        return 2

if __name__ == '__main__':
    sys.exit(main())