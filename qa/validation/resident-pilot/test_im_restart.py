"""Opt-in Linux/WSL smoke: two independent namespaces, no worker/model/browser."""
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess as sp
import sys
import unittest

ROOT = Path(__file__).resolve().parents[3]
STATE = Path('/run/resident')
USER, PEER, ADMIN = 'A-backup', 'A-peer', 'test-owner'
TARGET = dict(tenant='A', employee='A-sales', host='A-test-linux')
FIRST, SECOND = 'resident isolated first', 'resident isolated follow-up'
ENV = dict(PATH='/usr/sbin:/usr/bin:/sbin:/bin', HOME='/tmp', TMPDIR='/tmp', LANG='C.UTF-8')


def signature(token):
    return hashlib.sha256(token.encode('ascii')).hexdigest()


def child(phase):
    sys.path[:0] = [str(ROOT/'de-im/resident'), str(ROOT/'qa/validation/tenant-windows-chat')]
    import guest as prior
    import resident_im

    proof = json.load(sys.stdin)
    with resident_im.company(prior, STATE) as im:
        if phase == 'start':
            try:
                resident_im.enroll(im, prior.rt, dict(TARGET, tenant='B'), STATE)
            except RuntimeError as exc:
                assert str(exc) == 'RESIDENT_IM_DEVICE_TARGET'
            else:
                raise AssertionError('foreign workspace admitted')
            assert im._query('SELECT to_json(count(*)) FROM computers;') == 0
        pair = resident_im.enroll(im, prior.rt, TARGET, STATE)
        same_pair = resident_im.enroll(im, prior.rt, TARGET, STATE)
        assert pair[0] == same_pair[0] and signature(pair[1]) == signature(same_pair[1])
        device, token = pair
        ident = dict(device=device, dm=im.dm, other=im.other, group=im.group,
                     token_sha=signature(token), member_sha=signature(im._tokens[USER]),
                     owner_sha=signature(im.owner), peer_sha=signature(im._tokens[PEER]))
        started = im._query('SELECT to_json(pg_postmaster_start_time());')
        assert im.dm != im.other and im.port > 0
        for actor, role in ((USER, 'member'), (PEER, 'member'), (ADMIN, 'owner')):
            user = im._api(actor, '/api/auth/me')[1]
            assert user['user']['id'] == actor
            assert [(c['id'], c['role']) for c in user['companies']] == [('A', role)]
        for actor, room in ((USER, im.other), (PEER, im.dm)):
            status, _ = im._api(actor, f'/api/conversations/{room}/messages', expected=None)
            assert status == 404
        assert im.view(PEER, im.other) == im.sql(im.other) == []
        assert prior.rt.device_state(im, device)['devices'] == 1
        assert prior.rt.heartbeat_count(im) == 0
        if phase == 'start':
            assert im.view(USER, im.dm) == im.sql(im.dm) == []
            message = im.post(USER, im.dm, FIRST)
            previous = []
        else:
            assert started > proof.pop('started'), 'expected a new PostgreSQL postmaster'
            expected_id = proof.pop('message')
            assert ident == proof, 'restored IM identities differ'
            previous = [dict(id=expected_id, room=im.dm, author=USER, body=FIRST, quote=None)]
            assert im.view(USER, im.dm) == im.sql(im.dm) == previous
            message = im.post(USER, im.dm, SECOND, quote=expected_id)
        row = dict(id=message, room=im.dm, author=USER,
                   body=FIRST if phase == 'start' else SECOND,
                   quote=None if phase == 'start' else expected_id)
        assert im.view(USER, im.dm) == im.sql(im.dm) == previous + [row]
    # No raw tokens ever leave the private child process.
    if phase == 'start':
        print(json.dumps(dict(ident, message=message, started=started)))
    else:
        print('{"resumed":true}')


@unittest.skipUnless(os.environ.get('WEYAI_RESIDENT_IM_TEST') == '1', 'explicit offline WSL smoke only')
class ColdIM(unittest.TestCase):
    def test_native_cold_restart(self):
        self.assertTrue(sys.platform == 'linux' and os.geteuid() == 0)
        base = Path('/var/lib/weyai-resident')
        base.mkdir(mode=0o700, exist_ok=True)
        state = base/secrets.token_hex(8)
        state.mkdir(mode=0o700)
        program = r'''
set -Eeuo pipefail
[[ $$ = 1 && $(id -u) = 0 && $(ip -o link show | wc -l) = 1 ]]
mount --make-rprivate /
mount -t tmpfs -o noswap,size=1536m,nodev,nosuid,mode=1777 tmpfs /tmp
mount -t tmpfs -o noswap,size=64m,nodev,nosuid,mode=0755 tmpfs /run
install -d -m 700 /run/resident
mount --bind "$1" /run/resident
mount -o remount,bind,nosuid,nodev,noexec /run/resident
ip link set lo up
exec /usr/bin/python3 -IB "$2" child "$3"
'''
        try:
            proof = {}
            for phase in ('start', 'resume'):
                cp = sp.run(['/usr/bin/unshare', '--mount', '--propagation', 'private', '--net', '--pid',
                             '--fork', '--kill-child', '--mount-proc', '/bin/bash', '-c', program, '_',
                             str(state), str(Path(__file__).resolve()), phase], env=ENV,
                            input=json.dumps(proof), capture_output=True, text=True, timeout=150, check=False)
                self.assertEqual(cp.returncode, 0, cp.stderr)
                proof = json.loads(cp.stdout)
                self.assertFalse((state/'im/pg/postmaster.pid').exists(), 'private PostgreSQL did not stop')
                self.assertFalse((state/'im/pg/postgres.log').exists(), 'service diagnostics persisted')
                control = sp.check_output(['/usr/lib/postgresql/16/bin/pg_controldata', str(state/'im/pg')],
                                          env=ENV, text=True, timeout=5)
                self.assertRegex(control, r'(?m)^Database cluster state:\s+shut down$')
                for item in (state/'im').iterdir():
                    if item.is_file():
                        st = item.stat()
                        self.assertEqual((st.st_uid, st.st_gid, st.st_mode & 0o777), (0, 0, 0o600))
            self.assertEqual(proof, {'resumed': True})
        finally:
            shutil.rmtree(state)


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == 'child' and re.fullmatch('start|resume', sys.argv[2]):
        child(sys.argv[2])
    else:
        unittest.main()
