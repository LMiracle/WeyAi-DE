"""Offline acceptance of the delivered seat-boot ZIP against the cold-boot evidence."""

import hashlib
import io
import json
import os
from pathlib import Path
import runpy
import stat
import struct
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / 'de-client/transport/seat-boot'
BUILDER = SOURCE / 'packaging/build.py'
DELIVERY = ROOT / 'de-client/dist/pilot1/weyai-de-seat-boot_0.1.0-pilot1.zip'
DELIVERY_SHA256 = '4c2964c50d56d9d5e981a151961be4fb6f3bbf29bd2d6cbaa22519d2f5f38247'
EVIDENCE = ROOT / 'qa/evidence/verify13-seatboot-b08b745f014eed60'
MODULES = {
    'prepare.py': '/usr/libexec/weyai-de-seat/prepare.py',
    'weyai-de-seat-network.service': '/usr/lib/systemd/system/weyai-de-seat-network.service',
    'worker.conf': '/usr/lib/systemd/system/weyai-de-worker.service.d/20-seat-network.conf',
    'socket.conf': '/usr/lib/systemd/system/weyai-de-im-link.socket.d/20-seat-network.conf',
    'link.conf': '/usr/lib/systemd/system/weyai-de-im-link.service.d/20-seat-network.conf',
}


def sha256(blob):
    return hashlib.sha256(blob).hexdigest()


class SeatBootDelivery(unittest.TestCase):
    def test_archive_matches_installed_modules(self):
        receipt = json.loads((EVIDENCE / 'receipt.json').read_bytes())
        events = (EVIDENCE / 'events.jsonl').read_bytes()
        self.assertEqual((receipt['status'], receipt['exit']), ('PASS_LOCAL_ISOLATED_SEAT_COLDBOOT', 0))
        self.assertEqual(sha256(events), receipt['events_sha256'])
        installed = [row['data']['modules'] for line in events.splitlines()
                     if (row := json.loads(line))['stage'] == 'installed']
        self.assertEqual(len(installed), 1)
        self.assertEqual(set(installed[0]), set(MODULES.values()))

        raw = DELIVERY.read_bytes()
        self.assertEqual(sha256(raw), DELIVERY_SHA256)
        end = struct.unpack_from('<4s4H2IH', raw, len(raw) - 22)
        self.assertEqual(end[:5], (b'PK\x05\x06', 0, 0, len(MODULES), len(MODULES)))
        central_size, central_offset, comment_length = end[5:]
        self.assertEqual((central_offset + central_size, comment_length), (len(raw) - 22, 0))

        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            self.assertEqual(archive.namelist(), list(MODULES))
            self.assertEqual(archive.comment, b'')
            self.assertIsNone(archive.testzip())
            offset = 0
            for entry in archive.infolist():
                name = entry.filename
                with self.subTest(name=name):
                    self.assertEqual((entry.compress_type, entry.flag_bits), (zipfile.ZIP_STORED, 0))
                    self.assertEqual(entry.date_time, (1980, 1, 1, 0, 0, 0))
                    self.assertEqual((entry.create_system, entry.external_attr, entry.internal_attr),
                                     (3, (stat.S_IFREG | 0o644) << 16, 0))
                    self.assertEqual((entry.create_version, entry.extract_version), (20, 20))
                    self.assertEqual((entry.extra, entry.comment), (b'', b''))
                    self.assertEqual((entry.header_offset, entry.compress_size), (offset, entry.file_size))
                    # No hidden local extras, flags, data descriptors, or gaps.
                    encoded = name.encode('ascii')
                    header = struct.unpack_from('<4s5H3I2H', raw, offset)
                    self.assertEqual(header, (b'PK\x03\x04', 20, 0, 0, 0, 33, entry.CRC,
                                              entry.file_size, entry.file_size, len(encoded), 0))
                    self.assertEqual(raw[offset + 30:offset + 30 + len(encoded)], encoded)
                    offset += 30 + len(encoded) + entry.file_size
                    payload = archive.read(entry)
                    source = SOURCE / name
                    evidence_input = receipt['inputs'][source.relative_to(ROOT).as_posix()]
                    self.assertEqual(payload, source.read_bytes())
                    self.assertEqual(len(payload), evidence_input['size'])
                    self.assertEqual(sha256(payload), evidence_input['sha256'])
                    self.assertEqual(sha256(payload), installed[0][MODULES[name]])
            self.assertEqual(offset, central_offset)

    def test_two_independent_builds_match_delivery(self):
        # Run the same serialization used by the CLI in two fresh processes; keep
        # both comparison outputs in memory so no extra archives are written.
        code = ('import runpy, sys; builder = runpy.run_path(sys.argv[1]); '
                'sys.stdout.buffer.write(builder["archive_bytes"]())')
        outputs = []
        for cwd, zone, epoch in ((ROOT, 'UTC0', '1'), (EVIDENCE, 'JST-9', '2000000000')):
            run = subprocess.run([sys.executable, '-IB', '-c', code, str(BUILDER)], cwd=cwd,
                                 env=dict(os.environ, TZ=zone, SOURCE_DATE_EPOCH=epoch),
                                 capture_output=True, timeout=15)
            self.assertEqual(run.returncode, 0, run.stderr)
            outputs.append(run.stdout)
        delivered = DELIVERY.read_bytes()
        self.assertTrue(outputs[0] == outputs[1] == delivered,
                        [sha256(blob) for blob in (*outputs, delivered)])

    def test_cli_refuses_to_overwrite_delivery(self):
        before = (DELIVERY.read_bytes(), DELIVERY.stat().st_mtime_ns)
        run = subprocess.run([sys.executable, '-IB', str(BUILDER), str(DELIVERY.parent)], cwd=ROOT,
                             capture_output=True, timeout=15)
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertIn(b'OUTPUT_EXISTS', run.stderr)
        self.assertEqual(run.stdout, b'')
        self.assertEqual((DELIVERY.read_bytes(), DELIVERY.stat().st_mtime_ns), before)

    def test_refuses_unreviewed_content(self):
        build = runpy.run_path(str(BUILDER))['archive_bytes']
        with patch.object(Path, 'read_bytes', return_value=b'changed payload'):
            with self.assertRaisesRegex(ValueError, 'UNREVIEWED_PAYLOAD: prepare.py'):
                build()

    def test_refuses_linked_inputs_before_reading(self):
        build = runpy.run_path(str(BUILDER))['archive_bytes']
        for mode, links, attributes in ((stat.S_IFLNK, 1, 0), (stat.S_IFREG, 2, 0),
                                       (stat.S_IFREG, 1, stat.FILE_ATTRIBUTE_REPARSE_POINT)):
            with self.subTest(mode=mode, links=links, attributes=attributes):
                info = SimpleNamespace(st_mode=mode, st_nlink=links, st_file_attributes=attributes)
                with patch.object(Path, 'lstat', return_value=info), patch.object(Path, 'read_bytes') as read:
                    with self.assertRaisesRegex(ValueError, 'UNSAFE_PAYLOAD: prepare.py'):
                        build()
                    read.assert_not_called()


if __name__ == '__main__':
    unittest.main()
