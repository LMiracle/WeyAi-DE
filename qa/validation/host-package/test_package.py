"""Delivery contracts that also run on the development machine without admin privileges."""
import configparser
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SERVICE = ROOT / 'de-client/service'
PKG = SERVICE / 'packaging'
sys.path.insert(0, str(PKG))

class PackageContract(unittest.TestCase):
    def test_boot_requires_published_image_and_enrollment(self):
        text = (SERVICE / 'weyai-de-worker.service').read_text(encoding='utf8')
        for value in ('AssertPathExists=/etc/weyai-de/employee.boot.jsonl',
                      'AssertPathExists=/var/lib/weyai-de-host/current/release.json',
                      'BindReadOnlyPaths=/var/lib/weyai-de-host/current:/opt/weyai-de/running',
                      'NetworkNamespacePath=/run/netns/weyai-de', 'User=weyai-de-worker'):
            self.assertIn(value+'\n', text)

    def test_package_inventory_is_explicit(self):
        import build_host
        paths = set(build_host.PAYLOAD)
        self.assertEqual(paths, {'opt/weyai-de/service/resident.py',
                                'usr/lib/systemd/system/weyai-de-worker.service',
                                'usr/lib/sysusers.d/weyai-de-worker.conf',
                                'usr/libexec/weyai-de-host/publish.py',
                                'usr/share/doc/weyai-de-worker-host/README.md'})
        for path, (source, _) in build_host.PAYLOAD.items():
            self.assertTrue(source.is_file(), path)
        self.assertFalse(any('boot.json' in p or p.endswith('.zip') for p in paths))

    def test_fixed_read_set_and_fail_closed_on_unapproved_content(self):
        from publish import expected_leaves, Refused, EXE, ADDON, NATIVE
        body={'runtime_files':{n:'0'*64 for n in (EXE,NATIVE,ADDON)},'employee_files':{'engine.py':'a'*64,'employee.py':'b'*64},'runtime_manifest':'c'*64,'employee_manifest':'d'*64}
        leaves=expected_leaves(body)
        self.assertEqual(len(leaves),7)
        self.assertIn('active/'+EXE,leaves)
        for bad in ({'extra.py':'e'*64},{'engine.py':'bogus','employee.py':'b'*64}):
            with self.subTest(bad=bad),self.assertRaises(Refused):expected_leaves(dict(body,employee_files=bad))

if __name__=='__main__':unittest.main()
