"""Offboard one installed employee, leaving the private native IM tenant running.

The Career scope is the destructive boundary. The installed supervisor's own
context terminates the bwrap launcher and revokes its exact native device; the
seat context separately owns native IM, the relay listener and member sockets.
"""
from contextlib import ExitStack, redirect_stdout
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from career_bootstrap import require_scope
import delivery as d
import live_release as lr
from live_relay import Mailbox, listener
from live_web_inner import ACTOR, NativeWeb
from onboard_guest import EMPLOYEE, ORG, PROFILE, Onboarding, emit
from seat import error_code, require
from worker_host import IMAGE

DEVICE = re.compile(r'comp-[a-z0-9-]{1,80}')
PROC = Path('/proc')
# A02's SSH install and host publish produce these private, per-release copies.
# Do not delete the bootstrap package, trust roots, shared folders or source ZIPs.
SSH_SEAT = Path('/var/lib/weyai-de/seat')
PKG = Path('/tmp/a02-host-package')
INSTALL = {
    Path('/opt'): {d.SLOT, lr.LAYER, PROFILE},
    Path('/var/lib'): {SSH_SEAT/'current', SSH_SEAT/'runtime.zip', SSH_SEAT/'employee.zip', IMAGE, lr.APP},
    Path('/tmp'): {PKG/'etc/weyai-de/approval.json'},
}
SHARED = (d.SLOT.parent/'trusted', SSH_SEAT, IMAGE.parent, PKG,
          Path('/var/lib/weyai-de-worker'), Path('/run/weyai-de'))
CHECKS = ('agent_stopped', 'workspace_removed', 'install_removed', 'device_revoked', 'history_preserved')


class CareerMailbox(Mailbox):
    """Seal against listener submissions and discard outstanding relay work."""

    def __init__(self):
        super().__init__()
        self.sealed = False
        self.requests = self.canceled = 0

    def submit(self, body):
        with self.cv:
            require(not self.sealed, 'EMPLOYEE_DEPARTED')
            token = super().submit(body)
            self.requests += 1
            return token

    def seal(self):
        with self.cv:
            self.sealed = True
            if self.job is not None and 'body' in self.job:
                if self.job['phase'] in ('queued', 'issued'):
                    self.canceled += 1
                # Don't wake the worker into its ordinary unavailable/reply
                # path while it's still authorized. Discard the body/result now.
                self.job = dict(id=self.job['id'], phase='held', result=None)

    def cancel(self):
        with self.cv:
            require(self.sealed, 'DEPARTURE_MAILBOX_UNSEALED')
            if self.job is not None:
                self.job.update(phase='settled', result={'error': 'EMPLOYEE_DEPARTED'})
                self.cv.notify_all()

    def counts(self):
        with self.cv:
            return dict(local_model_requests=self.requests, local_model_canceled=self.canceled)


def identity(p):
    attrs = p.lstat()
    return attrs.st_dev, attrs.st_ino


def mount_table(file):
    rows = []
    for line in file.read_text().splitlines():
        left, right = line.split(' - ', 1)
        rows.append((left.split(), right.split()))
    return rows


def mount_at(table, point, dev):
    rows = [(l, r) for l, r in table if l[4] == str(point) and l[2] == '%s:%s' % (os.major(dev), os.minor(dev))]
    require(len(rows) == 1, 'DEPARTURE_MOUNT')
    return rows[0]


def private_fs(table, point):
    left, right = mount_at(table, point, point.stat().st_dev)
    require(left[3] == '/' and right[0] == 'tmpfs' and 'noswap' in right[2].split(',') and
            not any(v.startswith(('shared:', 'master:')) for v in left[6:]), 'DEPARTURE_PRIVATE_MOUNT')
    return identity(point)


def checked_paths(root, paths, mountpoints):
    """Reject unexpected top-level aliases or mounted subtrees before deletion."""
    result = []
    for path in sorted(paths):
        require(root in path.parents and path == path.resolve() and path.parent.is_dir() and
                path.parent.stat().st_dev == root.stat().st_dev and
                not any(path == m or path in m.parents or (root in m.parents and m in path.parents)
                        for m in mountpoints), 'DEPARTURE_INSTALL_SCOPE')
        if os.path.lexists(path):
            st = path.lstat()
            require(st.st_dev == root.stat().st_dev and (stat.S_ISREG(st.st_mode) or stat.S_ISDIR(st.st_mode)),
                    'DEPARTURE_INSTALL_SCOPE')
        result.append(path)
    return result


class Installations:
    """Pin the fixed paths to this fresh guest's tmpfs and block replacements."""

    def __init__(self):
        require_scope()
        table = mount_table(PROC/'self/mountinfo')
        self.mounts = {root: private_fs(table, root) for root in INSTALL}
        self.shared = {path: identity(path) for path in SHARED}
        self.paths = self._paths()
        require(not any(os.path.lexists(p) for p in self.paths), 'DEPARTURE_INSTALL_NOT_FRESH')
        self.installed = None

    def _paths(self):
        require_scope()
        table = mount_table(PROC/'self/mountinfo')
        mountpoints = [Path(left[4]) for left, _ in table]
        require({p: identity(p) for p in self.shared} == self.shared, 'DEPARTURE_SHARED_CHANGED')
        paths = []
        for root, targets in INSTALL.items():
            require(private_fs(table, root) == self.mounts[root], 'DEPARTURE_PRIVATE_MOUNT')
            paths.extend(checked_paths(root, targets, mountpoints))
        return paths

    def pin(self):
        self.installed = {p: identity(p) for p in self._paths()}

    def remove(self):
        paths = self._paths()
        require(self.installed is not None and {p: identity(p) for p in paths} == self.installed and
                shutil.rmtree.avoids_symlink_attacks, 'DEPARTURE_INSTALL_SCOPE')
        for path in paths:
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink()

    def absent(self):
        return self.installed is not None and not any(os.path.lexists(p) for p in self._paths())


def process_dirs():
    return [p for p in PROC.iterdir() if p.name.isascii() and p.name.isdecimal()]


@dataclass(frozen=True)
class Workspace:
    mount_ns: str
    pid_ns: str
    mount_id: str

    @classmethod
    def live(cls):
        """Observe the actual worker's cwd and its private bwrap /tmp mount."""
        candidates = []
        for p in process_dirs():
            try:
                argv = (p/'cmdline').read_bytes().split(b'\0')[:-1]
                if argv != [b'/usr/bin/python3', b'-IB', b'/de-live/live_employee.py']:
                    continue
                mnt, pid = (os.readlink(p/'ns'/name) for name in ('mnt', 'pid'))
                require(mnt != os.readlink(PROC/'self/ns/mnt') and pid != os.readlink(PROC/'self/ns/pid'),
                        'DEPARTURE_WORKSPACE_SCOPE')
                cwd = p/'cwd'
                tmp = p/'root/tmp'
                left, right = mount_at(mount_table(p/'mountinfo'), '/tmp', tmp.stat().st_dev)
                require(os.readlink(cwd) == '/tmp' and cwd.stat() == tmp.stat() and left[3] == '/' and
                        right[0] == 'tmpfs' and not any(v.startswith(('shared:', 'master:')) for v in left[6:]),
                        'DEPARTURE_WORKSPACE_SCOPE')
                candidates.append(cls(mnt, pid, left[0]))
            except (FileNotFoundError, ProcessLookupError):
                continue
        require(len(candidates) == 1, 'DEPARTURE_WORKSPACE_NOT_BOUND')
        return candidates[0]

    def alive(self, namespace, expected):
        for p in process_dirs():
            try:
                if os.readlink(p/'ns'/namespace) == expected:
                    return True
            except (FileNotFoundError, ProcessLookupError):
                continue
        return False

    def workspace_present(self):
        return self.alive('mnt', self.mount_ns)

    def members(self):
        members = {}
        for p in process_dirs():
            try:
                if os.readlink(p/'ns/pid') != self.pid_ns:
                    continue
                status = dict(line.split(':', 1) for line in (p/'status').read_text().splitlines() if ':' in line)
                members[int(p.name)] = status['State'].split()[0], int(status['PPid'])
            except (FileNotFoundError, ProcessLookupError):
                continue
        return members

    def reap_orphans(self):
        # The private PID 1 adopts the bwrap runtime after SIGTERM to its
        # launcher. Its exited descendant may retain a PID namespace as a
        # zombie, even though its mount namespace has already been released.
        for pid, (state, parent) in self.members().items():
            if state == 'Z' and parent == 1:
                try:
                    os.waitpid(pid, os.WNOHANG)
                except ChildProcessError:
                    pass  # The subsequent namespace read must prove absence.

    def evidence(self, removed):
        return dict(path='/tmp', filesystem='tmpfs', mount_id=self.mount_id, mount_namespace=self.mount_ns,
                    present_before=True, present_after=not removed, swap_limit=0)


class Career(Onboarding):
    def __init__(self, im, stack, box, model_base, admin):
        super().__init__(im, stack, box, model_base, admin)
        self.worker_context = stack.enter_context(ExitStack())
        self.workspace = self.installations = self.proc = None
        self.departure = self.history_before = None
        self.departure_error = None
        self.failed_proof = 'agent_stopped'

    def deploy(self, msg):
        # Do not perform extra setup for malformed/replayed deploys.
        if not self.reviewed or self.started or msg != {'op': 'deploy', **self.reviewed}:
            return super().deploy(msg)
        self.installations = Installations()
        stack, self.stack = self.stack, self.worker_context
        try:
            online = super().deploy(msg)
            self.proc = self.snapshot.__self__.proc  # pinned supervisor Status.snapshot
            self.workspace = Workspace.live()
            self.installations.pin()
            require(self.exclusive_binding() == online['device'], 'CAREER_DEVICE_NOT_EXCLUSIVE')
            return online
        except Exception:
            self.box.seal()
            self.worker_context.close()
            self.snapshot = None
            raise
        finally:
            self.stack = stack

    def exclusive_binding(self):
        binding = self.binding()
        if type(binding) is not dict or type(binding.get('device')) is not str or not DEVICE.fullmatch(binding['device']):
            return None
        device = binding['device']
        exact = self.im._query("""SELECT json_build_object('active', revoked_at IS NULL AND kind <> 'cloud',
            'assigned', ARRAY(SELECT p.id FROM participants p
              WHERE p.company_id=c.company_id AND p.computer_id=c.id ORDER BY p.id),
            'departed', (SELECT p.departed_at IS NOT NULL FROM participants p
              WHERE p.company_id=c.company_id AND p.id='A-sales' AND p.kind='agent'))
          FROM computers c WHERE c.company_id='A' AND c.id=:'device';""", device=device)
        return device if exact == dict(active=True, assigned=[EMPLOYEE], departed=False) else None

    def _device_revoked(self):
        device = self.departure['device']
        proof = self.im._query("""SELECT to_json(revoked_at IS NOT NULL AND status='offline'
            AND credential_hash IS NULL AND kind <> 'cloud')
          FROM computers WHERE company_id='A' AND id=:'device';""", device=device)
        _, roster = self.im._api(self.admin, '/api/computers')
        return proof is True and type(roster) is list and all(row['id'] != device for row in roster)

    def _history(self):
        native = self.im._query("""SELECT json_build_object(
          'tenant', (SELECT id FROM companies WHERE id='A'),
          'members', (SELECT json_agg(json_build_array(user_id,role) ORDER BY user_id)
            FROM company_members WHERE company_id='A'),
          'message_count', (SELECT count(*) FROM messages WHERE company_id='A'),
          'messages', (SELECT encode(sha256(convert_to(
              COALESCE(jsonb_agg(to_jsonb(m) ORDER BY conversation_id,sequence)::text,'[]'),'UTF8')), 'hex')
            FROM messages m WHERE company_id='A'));""")
        require(native['tenant'] == ORG and [ACTOR, 'member'] in native['members'], 'DEPARTURE_IM_TENANT')
        _, me = self.im._api(ACTOR, '/api/auth/me')
        require(NativeWeb._ordinary(me), 'DEPARTURE_IM_MEMBER')
        counts = {}
        for member, room in self.im.rooms.items():
            self.im._verify_room(room, 'direct', (member, EMPLOYEE))
            stored = self.im.sql(room)
            require(self.im.view(member, room) == stored, 'DEPARTURE_IM_HISTORY')
            counts[member] = len(stored)
        return native, counts

    def _native_departed(self):
        stored = self.im._query("""SELECT json_build_object('name',p.name,'departed',p.departed_at IS NOT NULL,
            'non_dm_memberships', (SELECT count(*) FROM conversation_members cm JOIN conversations c
              ON c.id=cm.conversation_id AND c.company_id=cm.company_id
              WHERE cm.company_id=p.company_id AND cm.participant_id=p.id AND c.kind <> 'direct'))
          FROM participants p WHERE p.company_id='A' AND p.id='A-sales' AND p.kind='agent';""")
        _, roster = self.im._api(ACTOR, '/api/participants')
        rows = [r for r in roster if r['id'] == EMPLOYEE and r['kind'] == 'agent']
        return (stored['departed'] is True and stored['non_dm_memberships'] == 0 and len(rows) == 1 and
                rows[0]['name'] == stored['name'] and bool(rows[0]['departedAt']))

    def _agent_stopped(self):
        return self.proc is not None and self.proc.poll() is not None and not self.workspace.members()

    def _retire(self):
        require_scope()
        first = None
        # Best effort, but never cross the file boundary if any employee process
        # or its mounts could remain. An error is exposed with independent facts.
        def step(proof, action):
            nonlocal first
            try:
                return action()
            except Exception as exc:
                if first is None:
                    first = (error_code(exc), proof)
                return None

        step('agent_stopped', self.worker_context.close)  # stops worker, then native DELETE computer
        def await_worker_exit():
            # The launcher's exit and adoption by this private PID 1 are not
            # atomic. Wait for all members of this exact namespace to disappear
            # before touching any files; never reap or signal other processes.
            deadline=time.monotonic()+6
            while True:
                self.workspace.reap_orphans()
                if self._agent_stopped() and not self.workspace.workspace_present():return
                require(time.monotonic()<deadline,'DEPARTURE_WORKER_ACTIVE')
                time.sleep(.05)
        step('agent_stopped', await_worker_exit)
        self.history_before = step('history_preserved', self._history)

        def mark_departed():
            _, ack = self.im._api(self.admin, '/api/agents/' + EMPLOYEE, method='DELETE')
            require(ack.get('ok') is True and bool(ack.get('departedAt')), 'DEPARTURE_NATIVE_REJECTED')

        def erase():
            require_scope()
            require(self._agent_stopped() and not self.workspace.workspace_present(), 'DEPARTURE_WORKER_ACTIVE')
            self.installations.remove()

        step('history_preserved', mark_departed)
        step('install_removed', erase)
        if self._agent_stopped():
            self.box.cancel()
        if first:
            self.departure_error, self.failed_proof = first

    def _observe(self):
        observations = {}
        failures = []

        def check(key, probe):
            try:
                observations[key] = probe() is True
            except Exception:
                observations[key] = False
            if not observations[key]:
                failures.append(key)

        check('agent_stopped', self._agent_stopped)
        check('workspace_removed', lambda: self.workspace is not None and not self.workspace.workspace_present())
        check('install_removed', lambda: self.installations is not None and self.installations.absent())
        check('device_revoked', self._device_revoked)
        check('history_preserved', lambda: self.history_before is not None and self._native_departed() and
              self._history() == self.history_before)
        if not failures and self.departure_error is not None:
            # A reported cleanup failure must not be promoted into complete.
            observations[self.failed_proof] = False
            failures.append(self.failed_proof)
        if failures:
            observations['unverified'] = failures
        if self.workspace is not None:
            observations['workspace'] = self.workspace.evidence(observations['workspace_removed'])
            observations['employee_process_exit'] = self.proc.poll()
        if self.installations is not None:
            observations['installation_paths'] = list(map(str, self.installations.paths))
        if self.history_before is not None:
            native, counts = self.history_before
            observations['history_room'] = self.im.rooms[ACTOR]
            observations['history_counts'] = dict(own_dm=counts[ACTOR], employee_dms=sum(counts.values()),
                                                  tenant_messages=native['message_count'])
        return {**observations, **self.box.counts()}

    def _departure_audit(self):
        require(self.departure is not None, 'DEPARTURE_NOT_ADMITTED')
        result = {**self.departure, **self._observe()}
        if self.departure_error or not all(result[key] is True for key in CHECKS):
            result['error'] = self.departure_error or 'DEPARTURE_UNVERIFIED'
        return result

    def _offboard(self, msg):
        require(set(msg) == {'op', 'profile', 'device'} and type(msg.get('profile')) is str and
                bool(d.SHA.fullmatch(msg['profile'])) and type(msg.get('device')) is str and
                bool(DEVICE.fullmatch(msg['device'])), 'DEPARTURE_BAD_REQUEST')
        target = dict(org=ORG, employee=EMPLOYEE, profile=msg['profile'], device=msg['device'])
        if self.departure is not None:
            require(target == self.departure, 'DEPARTURE_NOT_BOUND')
            return self._departure_audit()  # Replay reads, never mutates again.
        require(self.reviewed and self.snapshot is not None and msg['profile'] == self.reviewed['profile'] and
                msg['device'] == self.snapshot()['device'] and msg['device'] == self.exclusive_binding(),
                'DEPARTURE_NOT_BOUND')
        self.departure = target
        self.box.seal()
        try:
            self._retire()
        except Exception as exc:
            self.departure_error = error_code(exc)
        return self._departure_audit()

    def handle(self, msg):
        require(type(msg) is dict, 'BAD_REQUEST')
        op = msg.get('op')
        if op == 'model_take':
            job = self.box.take()
            if job is None: return None
            # Only the independently pinned employee appends this marker to its local
            # system slot after verifying the actual native event and message. Never
            # infer the ID from the latest user input, a queue position or its text.
            hdr = job['body']['messages'][0]
            require(hdr.get('role') in ('system','developer') and type(hdr.get('content')) is str, 'CAREER_ORIGIN_HEADER')
            persona, sep, mark = hdr['content'].rpartition('\nCAREER_ORIGIN ')
            fields = mark.split(' ')
            require(sep and persona and len(fields)==2 and fields[0]==self.im.rooms[ACTOR] and re.fullmatch(r'm-[A-Za-z0-9_-]{1,124}',fields[1]), 'CAREER_ORIGIN_HEADER')
            hdr['content']=persona
            return {**job,'origin':{'room':fields[0],'id':fields[1]}}
        if op == 'offboard':
            return self._offboard(msg)
        if op == 'departure_audit':
            require(set(msg) == {'op'}, 'DEPARTURE_BAD_REQUEST')
            return self._departure_audit()
        if self.departure is not None:
            if op == 'native_web' and msg.get('action') == 'rest' and msg.get('method') != 'GET':
                return {'status': 410, 'body': {'error': 'EMPLOYEE_DEPARTED'}}
            if op in ('review', 'deploy', 'audit'):
                require(False, 'EMPLOYEE_DEPARTED')
        return super().handle(msg)


def main():
    require_scope()
    # This PID1 owns an isolated release-module namespace. Both the reused
    # onboarding workflow and the installed supervisor must verify the career
    # manifest, not the older synthetic-question manifest. No host file changes.
    import onboard_guest, career_release
    onboard_guest.lr = career_release
    sys.modules['live_release'] = career_release
    import people
    import publish
    import worker
    output = sys.stdout
    with ExitStack() as stack, redirect_stdout(sys.stderr):
        worker.preinstall()
        worker.verify_sandbox()
        publish.isolated()
        im = stack.enter_context(people.company())
        box = CareerMailbox()
        rpc = Career(im, stack, box, stack.enter_context(listener(box)), people.ADMIN)
        emit(output, {'event': 'ready', 'data': {'phase': 'draft'}})
        while line := sys.stdin.buffer.readline((4 << 20) + 1):
            if len(line) > 4 << 20 or not line.endswith(b'\n'):
                break
            try:
                msg = json.loads(line)
                if msg == {'op': '_stop'}:
                    break
                data = rpc.handle(msg)
            except Exception as exc:
                emit(output, {'ok': False, 'error': error_code(exc)})
            else:
                emit(output, {'ok': True, 'data': data})


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        emit(sys.stdout, {'event': 'failed', 'error': error_code(exc)})
        sys.exit(2)
