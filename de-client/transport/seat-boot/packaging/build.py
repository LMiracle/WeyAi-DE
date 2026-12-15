"""Build the exact five components exercised by the final pilot seat cold boot."""

import argparse
import hashlib
import io
from pathlib import Path
import stat
import sys
import zipfile

SOURCE = Path(__file__).resolve().parents[1]
ARCHIVE = 'weyai-de-seat-boot_0.1.0-pilot1.zip'
# In archive order. Pinned from the installed.modules event of
# qa/evidence/verify13-seatboot-b08b745f014eed60, not from the build output.
MODULES = (
    ('prepare.py', '3715a0f0746d2c208213ecf5dc4e4b7dd300c57afb6ebd40bd9c2f6016dbced5'),
    ('weyai-de-seat-network.service', '320c8a5c2d33b5242e4c9b5f33b2ba8a0a09d5cb07695177c7f8d93d050848da'),
    ('worker.conf', '28a77ad8438fa582cb5bc3106e5ada4e0621f44e273caaec6883333b401c99bd'),
    ('socket.conf', 'ff956059662a8b3c202dfb48a18e5219e73abec503f139f369d67c9dace7c5a4'),
    ('link.conf', 'ff956059662a8b3c202dfb48a18e5219e73abec503f139f369d67c9dace7c5a4'),
)


def reviewed_bytes(name, digest):
    path = SOURCE / name
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError(f'UNSAFE_PAYLOAD: {name}')
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f'UNREVIEWED_PAYLOAD: {name}')
    return data


def archive_bytes():
    """Serialize the ZIP in memory before opening any output path."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', compression=zipfile.ZIP_STORED, allowZip64=False) as archive:
        for name, digest in MODULES:
            entry = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            entry.create_system = 3  # Unix metadata, including on Windows.
            entry.create_version = entry.extract_version = 20
            entry.external_attr = (stat.S_IFREG | 0o644) << 16
            archive.writestr(entry, reviewed_bytes(name, digest), compress_type=zipfile.ZIP_STORED)
    return buffer.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output_directory', type=Path, help='existing directory for the new ZIP')
    output = parser.parse_args().output_directory / ARCHIVE
    try:
        data = archive_bytes()
        with output.open('xb') as file:  # Exclusive creation: never replace existing paths.
            file.write(data)
    except FileExistsError:
        print(f'OUTPUT_EXISTS: {output}', file=sys.stderr)
        return 1
    except (OSError, ValueError) as exc:
        print(f'BUILD_REFUSED: {exc}', file=sys.stderr)
        return 1
    print(f'{hashlib.sha256(data).hexdigest()}  {output.name}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
