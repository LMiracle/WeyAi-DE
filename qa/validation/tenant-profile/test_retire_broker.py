"""Linux-only synthetic tests. No service, real account, or network is used."""
import hashlib
import os
from pathlib import Path
import select
import socket
import sqlite3
import subprocess
import sys
import tempfile
from threading import Event, Thread
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / 'de-client' / x) for x in ('service', 'distribution')]
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from tenant_activation import Broker, canon, seat_key
from tenant_profile_receiver import leaves

UID = GID = 65534  # numeric credentials only; no local account lookup
RID = 'a' * 32
PRIVATE_MOUNT_FIXTURE = False


@unittest.skipUnless(sys.platform == 'linux' and os.geteuid() == 0, 'Linux test credentials required')
class RetireBrokerTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(prefix='de-retire-unit-')
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        self.root.chmod(0o755)
        self.home = self.root / 'home'
        self.admin = self.root / 'admin'
        self.run = self.root / 'run'
        self.home.mkdir(mode=0o700)
        self.admin.mkdir(mode=0o700)
        self.run.mkdir(mode=0o700)
        self.private = Ed25519PrivateKey.generate()
        self.target = dict(tenant='test-org', employee='test-employee', workspace='test-workspace',
                           host='test-host', instance='test-instance')
        self.key = seat_key(self.target['tenant'], self.target['employee'])
        self.profiles = self.home / '.weyai-de-profiles'
        self.install = self.profiles / self.key
        self.state = self.profiles / 'r' / self.key[:24]
        self.install.mkdir(parents=True)
        self.state.mkdir(parents=True)
        self.public = self.private.public_key().public_bytes_raw().hex()
        self.proc = None
        self.effects = []
        self.old = self.release(1)
        digest = self.release(2)
        self.binding = dict(target=self.target, revision=2, digest=digest, computer='test-device', room='test-room')
        self.cfg = dict(self.binding, public=self.public)
        with sqlite3.connect(self.install / 'registration.sqlite') as con:
            con.execute('CREATE TABLE seat(id INTEGER PRIMARY KEY, reg TEXT NOT NULL, active TEXT)')
            reg = dict(target=self.target, revision=2, digest=digest, public=self.public)
            con.execute('INSERT INTO seat VALUES(1,?,?)', (canon(reg).decode(), digest))
        with sqlite3.connect(self.state / 'progress.sqlite') as con:
            con.execute('CREATE TABLE scope(k INTEGER PRIMARY KEY, binding TEXT NOT NULL)')
            con.execute('INSERT INTO scope VALUES(1,?)', (canon([self.target, 'test-device', 'test-room', 'test-owner']).decode(),))
        (self.state / 'worker.lock').touch()
        self.sibling = self.profiles / 'r' / ('f' * 24)
        self.sibling.mkdir()
        (self.sibling / 'keep').write_text('synthetic sibling')
        for p in (self.home, *self.home.rglob('*')):
            os.chown(p, UID, GID)
            if p.is_dir():
                p.chmod(0o700)
            elif p.parent in (self.install, self.state):
                p.chmod(0o600)
        self.credential = self.admin / (self.key + '.device')
        self.credential.write_text('synthetic-device-token')
        self.credential.chmod(0o600)
        self.registration = self.admin / (self.key + '.json')
        self.archived_registration = self.admin / (self.key + '.retired-registration')
        self.registration.write_bytes(canon(self.cfg))
        self.registration.chmod(0o600)

    def release(self, revision):
        prof = dict(host=self.target['host'], owner='test-owner', groups=[], skills=[], plugins=[],
                    soul='synthetic', agent='synthetic', memory='', rules='synthetic')
        cfg = dict(format='de-onboarding-config/1', tenant=self.target['tenant'], employee=self.target['employee'],
                   workspace=self.target['workspace'], revision=revision, profile=prof)
        digest = hashlib.sha256(canon(cfg)).hexdigest()
        body = dict(format='de-signed-onboarding/1', target=self.target, config=cfg, config_sha256=digest)
        dest = self.install / digest
        dest.mkdir()
        for name, content in dict(leaves(cfg), **{'release.json': canon(body),
                                                  'signature.hex': self.private.sign(canon(body)).hex().encode()}).items():
            f = dest / name
            f.write_bytes(content)
            f.chmod(0o400)
        return digest

    def launch(self, uid=UID):
        self.proc = subprocess.Popen(['/usr/bin/sleep', '30'], user=uid, group=GID, extra_groups=[])
        def cleanup():
            if self.proc.poll() is None:
                self.proc.kill()
            self.proc.wait(3)
        self.addCleanup(cleanup)
        return self.proc

    def broker(self, adapter=None, launch=None):
        from tenant_retire import make_retirement, move_registration
        def departure(binding):
            self.assertEqual(binding, self.binding)
            self.assertIsNotNone(self.proc.poll())
            self.effects.append('native')
            return dict(device_revoked=True, employee_departed=True, history_preserved=True)
        retire = make_retirement(self.cfg, self.admin, self.key, self.home, UID, GID, adapter or departure)
        return Broker(self.run, self.binding, UID, launch or self.launch, public=self.public,
                      retire=retire, state_directory=self.admin,
                      disable_registration=lambda: move_registration(self.registration, self.archived_registration, self.cfg))

    def sign(self, fmt, rid=RID, binding=None, expiry=None):
        ticket = dict(binding or self.binding, format=fmt, request_id=rid,
                      expires=int(time.time()) + 25 if expiry is None else expiry)
        return dict(ticket=ticket, signature=self.private.sign(canon(ticket)).hex())

    def start(self, broker):
        self.assertEqual(broker.accept(self.sign('de-activate/1')),
                         dict(state='start_requested', digest=self.binding['digest']))

    def test_stops_owned_child_and_cold_status_uses_proof_only(self):
        broker = self.broker()
        self.start(broker)
        sibling = subprocess.Popen(['/usr/bin/sleep', '30'], user=UID, group=GID, extra_groups=[])
        try:
            receipt = broker.accept(self.sign('de-retire/1'))
            self.assertEqual(receipt, dict(state='departed', digest=self.binding['digest'], request_id=RID,
                checks=dict(agent_stopped=True, device_revoked=True, employee_departed=True,
                            history_preserved=True, workspace_removed=True, install_removed=True)))
            self.assertIsNone(sibling.poll())
            self.assertFalse(self.install.exists())
            self.assertFalse(self.state.exists())
            self.assertFalse(self.credential.exists())
            self.assertEqual((self.sibling / 'keep').read_text(), 'synthetic sibling')
            cold = self.broker(adapter=lambda _: self.fail('status mutated'))
            self.assertEqual(cold.accept(self.sign('de-retire-status/1')), receipt)
            for req in (self.sign('de-retire/1', rid='b'*32), self.sign('de-activate/1', rid='c'*32),
                        self.sign('de-retire-status/1', rid='b'*32)):
                with self.assertRaises(ValueError):
                    cold.accept(req)
            self.assertEqual(cold.accept(self.sign('de-retire/1')), receipt)
            self.assertEqual(self.effects, ['native'])
        finally:
            sibling.kill()
            sibling.wait(3)

    def test_missing_or_unproven_process_cannot_authorize_removal(self):
        broker = self.broker(launch=lambda: self.launch(uid=0))
        # A root child is not a seat process (production must present separately pinned namespace proof).
        try:
            self.start(broker)
        except ValueError:
            pass
        result = broker.accept(self.sign('de-retire/1'))
        self.assertEqual(result['state'], 'pending_reconcile')
        self.assertFalse(any(result['checks'].values()))
        self.assertEqual(self.effects, [])
        self.assertTrue(self.state.exists())
        self.assertTrue(self.install.exists())
        self.assertTrue(self.credential.exists())
        self.assertFalse(self.registration.exists())
        self.assertEqual(self.archived_registration.read_bytes(), canon(self.cfg))

    def test_missing_child_and_invalid_ticket_fail_closed(self):
        broker = self.broker()
        bad = [self.sign('de-retire/1', binding=dict(self.binding, computer='other')),
               self.sign('de-retire/1', expiry=int(time.time()) - 1)]
        forged = self.sign('de-retire/1')
        forged['signature'] = '0' * 128
        for req in [*bad, forged, self.sign('de-retire-status/1')]:
            with self.assertRaises(ValueError):
                broker.accept(req)
        result = broker.accept(self.sign('de-retire/1'))
        self.assertFalse(any(result['checks'].values()))
        self.assertTrue(self.install.exists())
        self.assertEqual(self.effects, [])

    def test_partial_native_proof_retains_both_trees(self):
        def partial(_):
            self.effects.append('partial')
            return dict(device_revoked=True, employee_departed=False, history_preserved=False)
        broker = self.broker(partial)
        self.start(broker)
        out = broker.accept(self.sign('de-retire/1'))
        self.assertEqual(out['checks'], dict(agent_stopped=True, device_revoked=True, employee_departed=False,
                                            history_preserved=False, workspace_removed=False, install_removed=False))
        self.assertTrue(self.state.exists())
        self.assertTrue(self.install.exists())
        self.assertFalse(self.credential.exists())
        self.assertEqual(self.broker().accept(self.sign('de-retire-status/1')), out)
        self.assertEqual(self.effects, ['partial'])

    def test_workspace_proof_survives_later_install_failure(self):
        import tenant_retire
        clear = tenant_retire.clear

        def deny_install(fd, entries, check):
            if 'registration.sqlite' in entries:
                raise OSError('synthetic install I/O failure')
            return clear(fd, entries, check)

        broker = self.broker()
        self.start(broker)
        with patch.object(tenant_retire, 'clear', deny_install):
            out = broker.accept(self.sign('de-retire/1'))
        self.assertEqual(out['state'], 'pending_reconcile')
        self.assertTrue(out['checks']['workspace_removed'])
        self.assertFalse(out['checks']['install_removed'])
        self.assertFalse(self.state.exists())
        self.assertTrue(self.install.exists())
        self.assertEqual(self.broker().accept(self.sign('de-retire-status/1')), out)

    def test_tampered_old_revision_blocks_all_fs_cleanup(self):
        f = self.install / self.old / 'signature.hex'
        f.chmod(0o600)
        f.write_text('0' * 128)
        f.chmod(0o400)
        broker = self.broker()
        self.start(broker)
        out = broker.accept(self.sign('de-retire/1'))
        self.assertEqual(out['state'], 'pending_reconcile')
        self.assertTrue(out['checks']['history_preserved'])
        self.assertFalse(out['checks']['workspace_removed'])
        self.assertFalse(out['checks']['install_removed'])
        self.assertTrue(self.state.exists())
        self.assertTrue(self.install.exists())

    def test_runtime_hardlink_cannot_remove_either_tree(self):
        os.link(self.sibling / 'keep', self.state / 'alias')
        broker = self.broker()
        self.start(broker)
        out = broker.accept(self.sign('de-retire/1'))
        self.assertFalse(out['checks']['workspace_removed'])
        self.assertFalse(out['checks']['install_removed'])
        self.assertEqual((self.sibling / 'keep').read_text(), 'synthetic sibling')

    def test_runtime_wrong_device_cannot_remove_either_tree(self):
        db = self.state / 'progress.sqlite'
        with sqlite3.connect(db) as con:
            con.execute('UPDATE scope SET binding=?',
                        (canon([self.target, 'other-device', 'test-room', 'test-owner']).decode(),))
        broker = self.broker()
        self.start(broker)
        out = broker.accept(self.sign('de-retire/1'))
        self.assertFalse(out['checks']['workspace_removed'])
        self.assertFalse(out['checks']['install_removed'])
        self.assertTrue(self.state.is_dir())
        self.assertTrue(self.install.is_dir())

    def test_workspace_bind_mount_is_refused_even_on_same_filesystem(self):
        # Re-exec just this case in a private mount namespace, never adding a
        # bind to the invoking system namespace (even for a temporary path).
        if not PRIVATE_MOUNT_FIXTURE:
            subprocess.run(['/usr/bin/unshare', '--mount', '--propagation', 'private', '--',
                            sys.executable, '-B', __file__, 'RetireBrokerTests.test_workspace_bind_mount_is_refused_even_on_same_filesystem',
                            '--private-mount-fixture'], check=True, timeout=12)
            return
        target = self.state / 'mounted'
        target.mkdir(mode=0o700)
        os.chown(target, UID, GID)
        # The mount exists only in a private mount namespace for this test.
        subprocess.run(['/bin/mount', '--bind', str(self.sibling), str(target)], check=True, timeout=3)
        try:
            self.assertEqual(target.stat().st_dev, self.state.stat().st_dev)
            self.assertEqual(target.stat().st_ino, self.sibling.stat().st_ino)
            broker = self.broker()
            self.start(broker)
            out = broker.accept(self.sign('de-retire/1'))
            self.assertFalse(out['checks']['workspace_removed'])
            self.assertFalse(out['checks']['install_removed'])
            self.assertTrue(self.install.exists())
            self.assertEqual((self.sibling / 'keep').read_text(), 'synthetic sibling')
        finally:
            subprocess.run(['/bin/umount', str(target)], check=True, timeout=3)

    def test_socket_peer_gate_and_restart_republishes_receiver_marker(self):
        self.run.chmod(0o755)
        first = self.broker()
        self.start(first)
        proof = first.accept(self.sign('de-retire/1'))
        self.assertEqual(proof['state'], 'departed')
        self.assertTrue(first.receiver_fence.is_file())
        first.receiver_fence.unlink()  # model lost volatile /run only
        with socket.socket(socket.AF_UNIX) as stale:
            stale.bind(str(first.path))
        cold = self.broker(adapter=lambda _: self.fail('read-only status performed an IM call'))
        stop = Event()
        thread = Thread(target=cold.serve, args=(stop,), daemon=True)
        thread.start()
        try:
            until = time.monotonic() + 2
            while (not cold.receiver_fence.is_file() or cold.path.stat().st_uid != UID):
                self.assertLess(time.monotonic(), until)
                time.sleep(.01)
            request = canon(self.sign('de-retire-status/1', expiry=int(time.time()) + 50)) + b'\n'
            with socket.socket(socket.AF_UNIX) as unauthorized:
                unauthorized.settimeout(2)
                unauthorized.connect(str(cold.path))
                self.assertEqual(unauthorized.recv(512), b'{"error":"ACTIVATION_PEER"}\n')
            cmd = ('import socket,sys; s=socket.socket(socket.AF_UNIX); s.settimeout(2); '
                   's.connect(sys.argv[1]); s.sendall(sys.stdin.buffer.read()); '
                   'sys.stdout.buffer.write(s.makefile("rb").readline())')
            def files():
                return {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.admin.iterdir()}
            before = files()
            for _ in range(2):
                wire = subprocess.check_output([sys.executable, '-IBc', cmd, str(cold.path)],
                                               input=request, user=UID, group=GID, extra_groups=[], timeout=3)
                self.assertEqual(wire, canon(proof) + b'\n')
            self.assertEqual(files(), before)
        finally:
            stop.set()
            thread.join(3)
            self.assertFalse(thread.is_alive())

    def test_owned_namespace_stops_live_uid_descendant_and_its_session(self):
        from tenant_retire import OwnedWorker
        # No services, sockets or existing processes: a temporary loop contains
        # a single non-root descendant in an independent process session.
        script = ('import os,subprocess; p=subprocess.Popen(["/usr/bin/sleep","12"], '
                  'user=65534,group=65534,extra_groups=[],start_new_session=True); '
                  'os.write(1,b"READY\\n"); p.wait()')
        argv = [sys.executable, '-IBc', script]
        proc = subprocess.Popen(['/usr/bin/unshare', '--pid', '--fork', '--kill-child=SIGKILL', '--', *argv],
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        try:
            self.assertTrue(select.select([proc.stdout], [], [], 3)[0])
            self.assertEqual(proc.stdout.readline(), b'READY\n')
            worker = OwnedWorker(proc, UID, namespace=True, expected_argv=argv)
            try:
                self.assertTrue(worker.stop())
                self.assertIsNotNone(proc.returncode)
            finally:
                worker.close()
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(3)
            proc.stdout.close()


if __name__ == '__main__':
    if sys.argv[-1] == '--private-mount-fixture':
        sys.argv.pop()
        PRIVATE_MOUNT_FIXTURE = os.readlink('/proc/self/ns/mnt') != os.readlink(f'/proc/{os.getppid()}/ns/mnt')
        if not PRIVATE_MOUNT_FIXTURE:
            raise SystemExit('Private mount namespace required')
    unittest.main()
