"""Offline package contract; run from a private WSL /tmp working directory."""
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock


REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / 'de-client' / 'distribution'))
BASE = '2a' * 32
TARGET = dict(tenant='A', employee='A-sales', host='A-test-linux',
              instance='inst-sales-01', im='fixture-im-sales')
SOURCES = {
    'weekly_engine.py': ('weekly-addon/weekly_engine.py', b'raise AssertionError("not an installer")\n'),
    'weekly_resident.py': ('weekly-addon/weekly_resident.py', b'raise AssertionError("not an installer")\n'),
    'dsh.mjs': ('tools/weekly-sales/dsh.mjs', b"import './core.mjs';\n"),
    'core.mjs': ('tools/weekly-sales/core.mjs', b"import './aggregate.mjs';\n"),
    'aggregate.mjs': ('tools/weekly-sales/aggregate.mjs', b'export const ok = true;\n'),
}
META = ('manifest.json', 'manifest.sig')


def sha(data):
    return hashlib.sha256(data).hexdigest()


class WeeklyAddonTest(unittest.TestCase):
    def setUp(self):
        try:
            import weekly_addon
        except ModuleNotFoundError as e:
            if e.name != 'weekly_addon':
                raise
            self.fail('Standalone A03 package API not implemented')
        self.addon = weekly_addon
        tmp = tempfile.TemporaryDirectory(prefix='case-', dir=Path.cwd())
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.repo = self.home / 'repo'
        self.out = self.home / 'issue'
        self.archive = self.out / 'weekly.zip'
        self.dest = self.home / 'weekly'
        config = self.home / 'trusted-config'
        config.mkdir(mode=0o700)
        self.root = config / 'root.der'
        for rel, data in SOURCES.values():
            src = self.repo / 'de-client' / rel
            src.parent.mkdir(parents=True, exist_ok=True)
            src.write_bytes(data)

    def issue(self):
        receipt = self.addon.issue(self.repo, self.out, BASE, TARGET)
        self.root.write_bytes((self.out / 'root.der').read_bytes())
        return receipt

    def install(self, *, archive=None, root=None, base=BASE, target=TARGET, **kwargs):
        return self.addon.install(archive or self.archive, root or self.root, self.dest,
                                  base, target, **kwargs)

    def check_refused(self, code, **kwargs):
        with self.assertRaisesRegex(self.addon.Refused, f'^{code}$'):
            self.install(**kwargs)
        self.assertFalse(self.dest.exists())
        self.assertFalse(list(self.home.glob('.weekly-stage-*')))

    def repack(self, *, missing=None, changed=None, extra=None):
        edited = self.home / 'edited.zip'
        with zipfile.ZipFile(self.archive) as source, zipfile.ZipFile(edited, 'w') as out:
            for item in source.infolist():
                if item.filename == missing:
                    continue
                data = source.read(item)
                if changed and item.filename == changed[0]:
                    data = changed[1]
                out.writestr(item, data)
            if extra:
                out.writestr(extra, b'not an allowed member')
        return edited

    def test_issue_install_receipts_and_no_legacy_writes(self):
        self.out.mkdir()
        legacy = {'runtime.zip': b'frozen runtime', 'employee.zip': b'frozen employee'}
        for name, data in legacy.items():
            (self.out / name).write_bytes(data)
        (self.repo / 'de-client' / 'tools' / 'weekly-sales' / 'ignored.mjs').write_bytes(b'ignored')
        issued = self.issue()
        zip_sha = sha(self.archive.read_bytes())
        expected_files = {n: sha(data) for n, (_, data) in SOURCES.items()}
        self.assertEqual(set(p.name for p in self.out.iterdir()), set(legacy) | {'weekly.zip', 'root.der'})
        self.assertEqual({n: (self.out / n).read_bytes() for n in legacy}, legacy)
        with zipfile.ZipFile(self.archive) as z:
            self.assertCountEqual(z.namelist(), [*META, *SOURCES])
            self.assertEqual(json.loads(z.read('manifest.json')), {
                'format': 'de-weekly-addon/1', 'base_release': BASE, 'target': TARGET,
                'capability': 'read_weekly_sales', 'files': expected_files,
            })
            expected_metadata = {name: z.read(name) for name in META}
        expected = dict(addon_sha256=zip_sha, base_release=BASE, files=expected_files)
        self.assertEqual({k: issued[k] for k in expected}, expected)
        self.assertEqual(issued['root_sha256'], sha(self.root.read_bytes()))
        (self.out / 'root.der').unlink()  # installer only has the separately provisioned root
        self.assertEqual(self.install(candidate_sha256=zip_sha), expected)
        self.assertEqual({p.name: p.read_bytes() for p in self.dest.iterdir()},
                         expected_metadata | {n: data for n, (_, data) in SOURCES.items()})

    def test_employee_can_read_but_cannot_write_install(self):
        self.issue()
        self.install()
        for path in (self.dest, *self.dest.iterdir()):
            st = path.stat()
            self.assertEqual((st.st_uid, st.st_gid), (0, 0))
            self.assertEqual(stat.S_IMODE(st.st_mode), 0o755 if path == self.dest else 0o444)
        # The enclosing /tmp probe is private; an inherited directory fd isolates
        # the employee access check to the permissions of weekly/ and its members.
        fd = os.open(self.dest, os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close, fd)
        subprocess.run([sys.executable, '-B', '-c', '''
import os
import sys
from pathlib import Path
os.fchdir(int(sys.argv[1]))
os.setgroups([])
os.setgid(65534)
os.setuid(65534)
assert os.access('.', os.R_OK | os.X_OK) and not os.access('.', os.W_OK)
for name in sys.argv[2:]:
    assert Path(name).read_bytes() and not os.access(name, os.W_OK)
''', str(fd), *SOURCES], pass_fds=(fd,), check=True)

    def test_wrong_base_or_malformed_sha(self):
        self.issue()
        self.check_refused('BINDING', base='3b' * 32)
        self.check_refused('BASE_RELEASE', base=BASE.upper())

    def test_wrong_target_each_component_or_invalid_schema(self):
        self.issue()
        for component in TARGET:
            with self.subTest(component=component):
                self.check_refused('BINDING', target=dict(TARGET, **{component: 'different'}))
        incomplete = {k: v for k, v in TARGET.items() if k != 'im'}
        self.check_refused('TARGET', target=incomplete)
        self.check_refused('TARGET', target=dict(TARGET, extra='different'))

    def test_candidate_pin_is_for_whole_archive(self):
        self.issue()
        self.check_refused('CANDIDATE_SHA256', candidate_sha256='0b' * 32)
        altered = self.home / 'trailing.zip'
        altered.write_bytes(self.archive.read_bytes() + b'trailing data')
        self.check_refused('CANDIDATE_SHA256', archive=altered, candidate_sha256=sha(self.archive.read_bytes()))
        self.check_refused('MEMBERS', archive=altered)

    def test_separate_trusted_root_rejects_other_issue(self):
        self.issue()
        other = self.home / 'other'
        self.addon.issue(self.repo, other, BASE, TARGET)
        self.check_refused('SIGNATURE', root=other / 'root.der')

    def test_other_capability_signed_by_provisioned_key_is_refused(self):
        with mock.patch.object(self.addon, '_CAPABILITY', 'read_other_sales'):
            self.issue()
        self.check_refused('BINDING')

    def test_modified_manifest_rejects_signature(self):
        self.issue()
        with zipfile.ZipFile(self.archive) as z:
            raw = z.read('manifest.json')
        edited = self.repack(changed=('manifest.json', raw.replace(b'read_weekly_sales', b'read_other_sales!')))
        self.check_refused('SIGNATURE', archive=edited)

    def test_modified_payload_rejects_digest_including_aggregate(self):
        self.issue()
        for name, (_, data) in SOURCES.items():
            with self.subTest(name=name):
                self.check_refused('PAYLOAD', archive=self.repack(changed=(name, data + b'// changed\n')))

    def test_archive_missing_aggregate_or_with_extra_member_is_refused(self):
        self.issue()
        self.check_refused('MEMBERS', archive=self.repack(missing='aggregate.mjs'))
        self.check_refused('MEMBERS', archive=self.repack(extra='README.md'))

    def test_issue_missing_aggregate_creates_no_output(self):
        (self.repo / 'de-client' / SOURCES['aggregate.mjs'][0]).unlink()
        with self.assertRaisesRegex(self.addon.Refused, '^SOURCE$'):
            self.issue()
        self.assertFalse(self.out.exists())

    def test_issue_refuses_existing_artifacts(self):
        self.issue()
        paths = (self.archive, self.out / 'root.der')
        before = [(p.stat().st_ino, p.read_bytes()) for p in paths]
        with self.assertRaisesRegex(self.addon.Refused, '^OUTPUT_EXISTS$'):
            self.issue()
        self.assertEqual([(p.stat().st_ino, p.read_bytes()) for p in paths], before)

    def test_install_refuses_employee_writable_parent(self):
        self.issue()
        parent = self.home / 'untrusted'
        parent.mkdir()
        parent.chmod(0o777)
        dest = parent / 'weekly'
        with self.assertRaisesRegex(self.addon.Refused, '^DEST_PARENT$'):
            self.addon.install(self.archive, self.root, dest, BASE, TARGET)
        self.assertEqual(list(parent.iterdir()), [])

    def test_repeat_never_overwrites_or_merges(self):
        self.issue()
        self.install()
        before = {p.name: (p.stat().st_ino, p.read_bytes()) for p in self.dest.iterdir()}
        with self.assertRaisesRegex(self.addon.Refused, '^DEST_EXISTS$'):
            self.install()
        self.assertEqual({p.name: (p.stat().st_ino, p.read_bytes()) for p in self.dest.iterdir()}, before)
        self.assertFalse(list(self.home.glob('.weekly-stage-*')))

    def test_late_empty_directory_is_preserved(self):
        self.issue()
        publish = self.addon._publish
        inode = []

        def create_before_commit(stage, dest):
            self.assertFalse(dest.exists())
            dest.mkdir()
            inode.append(dest.stat().st_ino)
            publish(stage, dest)

        with mock.patch.object(self.addon, '_publish', create_before_commit):
            with self.assertRaisesRegex(self.addon.Refused, '^DEST_EXISTS$'):
                self.install()
        self.assertEqual(self.dest.stat().st_ino, inode[0])
        self.assertEqual(list(self.dest.iterdir()), [])
        self.assertFalse(list(self.home.glob('.weekly-stage-*')))

    def test_staged_readback_failure_is_not_published(self):
        self.issue()
        readback = self.addon._readback

        def altered_stage(stage, values):
            path = stage / 'aggregate.mjs'
            path.chmod(0o600)
            path.write_bytes(b'not the authenticated bytes')
            readback(stage, values)

        with mock.patch.object(self.addon, '_readback', altered_stage):
            self.check_refused('READBACK')

    def test_real_checkout_round_trip_and_javascript_import_closure(self):
        # Exercise the full producer/consumer bytes without importing any payload.
        self.addon.issue(REPO, self.out, BASE, TARGET)
        self.root.write_bytes((self.out / 'root.der').read_bytes())
        expected = {name: (REPO / 'de-client' / rel).read_bytes()
                    for name, (rel, _) in SOURCES.items()}
        zip_sha = sha(self.archive.read_bytes())
        self.assertEqual(self.install(candidate_sha256=zip_sha), dict(
            addon_sha256=zip_sha, base_release=BASE, files={n: sha(v) for n, v in expected.items()}))
        for name, original in expected.items():
            self.assertEqual((self.dest / name).read_bytes(), original)
        imports = {}
        for name in ('dsh.mjs', 'core.mjs', 'aggregate.mjs'):
            installed = (self.dest / name).read_text(encoding='utf-8')
            imports[name] = set(re.findall(r"^import .*?from ['\"](\./[^'\"]+)['\"]", installed, re.M))
            for dependency in imports[name]:
                self.assertTrue(((self.dest / name).parent / dependency).is_file())
        self.assertEqual(imports, {'dsh.mjs': {'./core.mjs'}, 'core.mjs': {'./aggregate.mjs'}, 'aggregate.mjs': set()})


if __name__ == '__main__':
    unittest.main()
