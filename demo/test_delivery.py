"""D1 checks with no external services. In WSL: `python3 -IB demo/test_delivery.py`.

Run with `--wsl` on Windows for one bounded full D1 namespace. The worker is
not started by this test: D2/D3 and the public UI belong to the parent run.
"""
from pathlib import Path
from types import SimpleNamespace
import hashlib
import json
import os
import secrets
import subprocess as sp
import sys
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(HERE))
import delivery


def fixture():
    return SimpleNamespace(rooms={'A-backup': 'room-backup', 'A-peer': 'room-peer',
                                  'A-requester': 'room-requester'})


@unittest.skipUnless(sys.platform == 'linux', 'A02 product definitions require Linux')
class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.im = fixture()
        self.worker = patch.object(delivery, '_employee_bytes', return_value=b'# employee test fixture\n')
        self.worker.start()
        self.addCleanup(self.worker.stop)

    def test_owner_room_and_exact_content_define_release(self):
        backup = delivery.review('A-backup', self.im)
        peer = delivery.review('A-peer', self.im)
        self.assertNotEqual(peer['release'], backup['release'])
        c = peer['content']
        self.assertEqual((c['owner'], c['room']), ('A-peer', 'room-peer'))
        self.assertEqual(c['employee_sha256'], hashlib.sha256(b'# employee test fixture\n').hexdigest())
        self.assertEqual(set(c['data_sha256']), {'sales.csv', 'refunds.csv'})
        session = hashlib.sha256(b'["A","A-sales","room-peer"]').hexdigest()[:24]
        self.assertEqual(c['session_binding']['session_id'], 'de-' + session)
        self.assertEqual(peer['release'], hashlib.sha256(delivery._canon(c)).hexdigest())
        self.assertEqual(delivery.review('A-peer', self.im), peer)

    def test_refuse_owner_outside_two_named_people(self):
        for owner in ('A-requester', 'A-manager', '../A-peer', None, ['A-peer']):
            with self.subTest(owner=owner), self.assertRaisesRegex(ValueError, '^DEMO_OWNER$'):
                delivery.review(owner, self.im)
        self.im.rooms['A-peer'] = self.im.rooms['A-backup']
        with self.assertRaisesRegex(ValueError, '^DEMO_ROOM$'):
            delivery.review('A-peer', self.im)

    def test_review_changes_if_employee_source_changes(self):
        a = delivery.review('A-peer', self.im)['release']
        with patch.object(delivery, '_employee_bytes', return_value=b'# different approved candidate\n'):
            self.assertNotEqual(delivery.review('A-peer', self.im)['release'], a)

    def test_cannot_approve_or_install_outside_private_pid1(self):
        with self.assertRaisesRegex(ValueError, '^DEMO_PRIVATE_PID1_REQUIRED$'):
            delivery.approve('A-peer', self.im, 'a' * 64)
        with self.assertRaisesRegex(ValueError, '^DEMO_PRIVATE_PID1_REQUIRED$'):
            delivery.install('A-peer', self.im)


def namespace():
    import sqlite3
    sys.path[:0] = [str(REPO / 'qa/validation/a02-web'), str(REPO / 'qa/validation/a04-owner')]
    import people
    import publish
    import worker as w
    publish.isolated()
    w.preinstall()
    w.verify_sandbox()

    def rejected(fn, call, code):
        try:
            fn(*call)
        except ValueError as ex:
            assert str(ex) == code, str(ex)
        else:
            raise AssertionError('unexpectedly authorized: ' + code)
        assert not any(publish.SEAT.iterdir()) and not delivery.SLOT.exists()

    with people.company() as im:
        seen = delivery.review('A-peer', im)['release']
        rejected(delivery.install, ('A-peer', im), 'DEMO_NOT_APPROVED')
        rejected(delivery.approve, ('A-backup', im, seen), 'DEMO_STALE_REVIEW')
        rejected(delivery.approve, ('A-peer', im, 'a' * 64), 'DEMO_STALE_REVIEW')
        assert delivery.approve('A-peer', im, seen)['release'] == seen
        assert not any(publish.SEAT.iterdir()) and not delivery.SLOT.exists()
        rejected(delivery.install, ('A-backup', im), 'DEMO_NOT_APPROVED')
        with patch.object(delivery, '_employee_bytes', return_value=b'# drift after approval\n'):
            rejected(delivery.install, ('A-peer', im), 'DEMO_NOT_APPROVED')
        slot, release, facts = delivery.install('A-peer', im)
        assert slot == delivery.SLOT and release == seen and facts == delivery.check(slot, release)
        assert facts['owner'] == 'A-peer' and facts['room'] == im.rooms['A-peer']
        assert facts['base_owner'] == 'A-backup' and facts['base_ssh_verbs'] == [
            'probe', 'upload-runtime', 'upload-employee', 'apply', 'inspect']
        assert facts['im_online'] is None and facts['actual_install']['verified'] is True
        manifests = json.loads((slot/'deployment/seat.json').read_bytes())
        base = json.loads((publish.SEAT/'current/active/manifest.json').read_bytes())['config']
        assert (manifests['owner'], base['owner'], manifests['review']) == ('A-peer', 'A-backup', seen)
        assert hashlib.sha256((slot/'employee.py').read_bytes()).hexdigest() == facts['actual_install']['employee_sha256']
        assert sp.check_output([*w.sandbox(), '--ro-bind', str(slot), '/opt/weyai-de/demo-seat',
                                '--', *w.DROP, '/usr/bin/python3', '-IB', '-c',
                                'import os; from pathlib import Path as P; p=P("/opt/weyai-de/demo-seat"); '
                                'assert os.geteuid()==61124 and os.statvfs(p).f_flag & os.ST_RDONLY; '
                                'compile((p/"employee.py").read_bytes(), "employee.py", "exec"); print("EMPLOYEE_READONLY")'],
                               env=w.ENV, umask=0o022, timeout=12).strip() == b'EMPLOYEE_READONLY'
        try:
            delivery.install('A-peer', im)
        except ValueError as ex:
            assert str(ex) == 'DEMO_TARGET_NOT_EMPTY'
        else:
            raise AssertionError('second install unexpectedly accepted')
        with sqlite3.connect(delivery.CONTROL_DB.as_uri()+'?mode=ro', uri=True) as db:
            assert db.execute('select event from events order by id').fetchall() == [
                ('staged',), ('approved',), ('dispatch_reserved',), ('installed_verified',)]
        print(json.dumps(facts, sort_keys=True), flush=True)


def windows():
    assert os.name == 'nt'
    wsl = ['wsl.exe', '-d', 'Ubuntu-22.04', '-u', 'root', '--cd', str(REPO), '--exec']
    scope = 'weyai-demo-delivery-' + secrets.token_hex(8) + '.scope'
    script = (REPO/'qa/validation/a02-web/namespace.sh').read_text(encoding='utf-8')
    old = 'qa/validation/a02-web/scenario.py "$1"'
    assert script.count(old) == 1
    script = script.replace(old, 'demo/test_delivery.py --prepared')
    cmd = [*wsl, '/usr/bin/env', '-i', 'PATH=/usr/sbin:/usr/bin:/bin', 'LANG=C.UTF-8',
           'HOME=/tmp', 'TMPDIR=/tmp', '/usr/bin/systemd-run', '--quiet', '--scope',
           '--unit='+scope, '--property=MemorySwapMax=0', '--property=RuntimeMaxSec=220s',
           '--property=TimeoutStopSec=5s', '--', '/usr/bin/unshare', '--mount', '--uts', '--pid',
           '--fork', '--kill-child', '--ipc', '--net', '--mount-proc', '--', '/bin/bash', '-s', '--', 'accept']
    result = sp.run(cmd, input=script.encode('utf-8'), timeout=240)
    state = sp.check_output([*wsl, '/usr/bin/systemctl', 'show', '-p', 'ActiveState', '--value', scope], timeout=10)
    assert state.strip() in (b'inactive', b'failed'), state
    return result.returncode


if __name__ == '__main__':
    if sys.argv[1:] == ['--prepared']:
        namespace()
    elif sys.argv[1:] == ['--wsl']:
        sys.exit(windows())
    else:
        unittest.main(verbosity=2)
