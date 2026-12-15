"""DE-Server transport for one immutable Docker Desktop employee."""
import json
import re
import secrets

from docker_runtime_docker import BASE_ARGS, CONTEXT, ENGINE, ENTRY, HEX, IDENT, LABEL, SHA, VOLUME
from docker_runtime_docker import Desktop, gate, mount, public_ports, unsafe_host
from docker_departure_inspection import observe
from store import Problem, canon, digest, need

TARGET = ('tenant', 'workspace', 'employee', 'host', 'instance')
BINDING = set(TARGET) | {'context', 'engine_id', 'image_id', 'relay_id', 'boot_volume', 'revision', 'digest'}
PAIR_BINDING = BINDING | {'pair_volume', 'pair_owner'}
FIELDS = {'authorize': {'public'}, 'apply': {'body', 'signature'}, 'inspect': set(),
          'activate': {'ticket', 'signature'}, 'presence': set()}
PAIR_FIELDS = {'pair': {'ticket', 'signature'}, 'pair_status': {'ticket', 'signature'}}
PAIR_HELPERS = {'pair_approve', 'pair', 'pair_status', 'pair_ready'}
PAIR_ERROR = 'PAIR_RECONCILE_REQUIRED'


def valid(regex, v):
    return type(v) is str and bool(regex(v))


def labels(ins):
    return (ins.get('Config') or {}).get('Labels') or {}


class DockerTarget:
    def __init__(self, binding):
        need(type(binding) is dict and set(binding) in (BINDING, PAIR_BINDING) and binding['context'] == CONTEXT and
             all(valid(IDENT, binding[k]) for k in TARGET) and valid(VOLUME, binding['boot_volume']) and
             valid(ENGINE, binding['engine_id']) and valid(SHA, binding['image_id']) and
             valid(HEX, binding['relay_id']) and valid(HEX, binding['digest']) and
             type(binding['revision']) is int and 0 < binding['revision'] < 2**53, 400, 'DOCKER_BINDING')
        self._binding = dict(binding)
        self._target = {k: binding[k] for k in TARGET}
        self.user = 'docker:' + binding['instance']
        self._seat = digest(canon([binding[k] for k in ('engine_id', 'tenant', 'employee', 'instance')]).encode())
        self._name = 'weyde-' + self._seat[:32]
        self._vol = {k: self._name + '-' + k for k in ('signed', 'state', 'control')}
        need(binding['boot_volume'] not in self._vol.values(), 400, 'DOCKER_BINDING')
        self._vol['boot'] = binding['boot_volume']
        self._targeted = set(binding) == PAIR_BINDING
        if self._targeted:
            need(valid(VOLUME, binding['pair_volume']) and binding['pair_volume'] not in self._vol.values() and
                 valid(IDENT, binding['pair_owner']) and binding['pair_owner'] != binding['employee'], 400, 'DOCKER_BINDING')
            self._vol['pair'] = binding['pair_volume']
        self._prefix = {LABEL + k: binding[k] for k in ('tenant', 'employee', 'instance')}
        self._owned = {LABEL + k: str(binding[k]) for k in ('workspace', 'host', 'engine_id', 'image_id', 'relay_id', 'revision', 'digest')}

    def _request(self, target, revision, sha):
        need(type(target) is dict and target == self._target and type(revision) is int and
             revision == self._binding['revision'] and sha == self._binding['digest'], 409, 'TARGET_MISMATCH')
        return dict(target=dict(self._target), revision=revision, digest=sha)

    def _labels(self, role):
        l = dict(self._prefix, **{LABEL + 'role': role})
        return l if role in ('relay', 'boot', 'pair') else dict(l, **self._owned)

    def _has_labels(self, actual, role):
        return all(actual.get(k) == v for k, v in self._labels(role).items())

    def _safety(self, d):
        self._image(d)
        relay = self._relay(d)
        self._volume(d, 'boot')
        if self._targeted:
            self._volume(d, 'pair')
        return self._started(relay)

    def _image(self, d):
        b = self._binding
        im = d.obj('image', 'inspect', b['image_id'], code='DOCKER_IMAGE')
        c = im.get('Config') or {}
        version = 'employee-pair-v1' if self._targeted else 'employee-v1'
        need(im.get('Id') == b['image_id'] and (im.get('Os'), im.get('Architecture')) == ('linux', 'amd64') and
             (c.get('Labels') or {}).get(LABEL + 'image') == version and c.get('Entrypoint') == list(ENTRY) and
             not c.get('Volumes') and not c.get('ExposedPorts'), 409, 'DOCKER_IMAGE')

    def _relay(self, d, *, safety_metadata_only=False):
        relay_id = self._binding['relay_id']
        relay = d.obj('container', 'inspect', relay_id, code='DOCKER_RELAY')
        h, s = (relay.get(k) or {} for k in ('HostConfig', 'State'))
        nets = (relay.get('NetworkSettings') or {}).get('Networks') or {}
        need(relay.get('Id') == relay_id and self._has_labels(labels(relay), 'relay') and
             h.get('NetworkMode') == 'none' and set(nets) <= {'none'} and not unsafe_host(h) and
             not public_ports(relay) and s.get('Running') is True and not s.get('Paused') and not s.get('Restarting') and
             all(m.get('Type') in ('volume', 'tmpfs') for m in relay.get('Mounts', [])) and
             type(s.get('StartedAt')) is str and s['StartedAt'] not in ('', '0001-01-01T00:00:00Z'), 409, 'DOCKER_RELAY')
        for m in relay.get('Mounts', []):
            # Docker 'local' volumes may wrap a host bind or a remote filesystem;
            # inspecting only the mount Type does not rule that out.
            if m.get('Type') == 'volume':
                n = m.get('Name')
                need(valid(VOLUME, n) and m.get('Driver') == 'local' and
                     (not self._targeted or n not in self._vol.values()) and
                     m.get('Destination') not in ('/run/docker.sock', '/var/run/docker.sock'), 409, 'DOCKER_RELAY')
                args = ('--format', '{"Name":{{json .Name}},"Driver":{{json .Driver}},"Scope":{{json .Scope}},'
                                     '"HasOptions":{{if .Options}}true{{else}}false{{end}}}') if safety_metadata_only else ()
                v = d.obj('volume', 'inspect', *args, n, code='DOCKER_RELAY')
                safe = v.get('HasOptions') is False if safety_metadata_only else not v.get('Options')
                need(v.get('Name') == n and v.get('Driver') == 'local' and v.get('Scope') == 'local' and
                     safe, 409, 'DOCKER_RELAY')
        return relay

    def _volume(self, d, role, optional=False):
        n = self._vol[role]
        v = d.obj('volume', 'inspect', n, allow_missing=optional, code='DOCKER_VOLUME')
        if v is None:
            return False
        need(v.get('Name') == n and v.get('Driver') == 'local' and v.get('Scope') == 'local' and
             not v.get('Options') and self._has_labels(v.get('Labels') or {}, role), 409, 'DOCKER_VOLUME')
        return True

    def _volumes(self, d, *, create=False):
        exists = {role: self._volume(d, role, optional=True) for role in ('signed', 'state', 'control')}
        if not create:
            need(all(exists.values()) or not any(exists.values()), 409, 'DOCKER_VOLUME')
            return all(exists.values())
        for role, found in exists.items():
            if not found:
                d.exec('volume', 'create', '--driver=local', *self._label_args(role), self._vol[role], code='DOCKER_VOLUME')
                self._volume(d, role)
        return True

    def _label_args(self, role):
        return [v for k, value in sorted(self._labels(role).items()) for v in ('--label', k + '=' + value)]

    def _mounts(self, specs):
        return [arg for role, path, ro in specs for arg in mount(self._vol[role], path, ro)]

    def _helper(self, d, mode, req, specs=(), *, code='DOCKER_SEAT_UNAVAILABLE', init=False):
        # Verify everything before Docker can attach a named volume. No auto-created volume
        # is accepted as authorized input. Only the fixed pair writer joins the donor.
        pairing = mode in PAIR_HELPERS
        writer = mode == 'pair'
        need(all(role not in ('boot', 'pair') for role, _, _ in specs) and
             (not pairing or self._targeted and not specs and not init), 409, 'DOCKER_VOLUME')
        actual = [('boot', '/boot-data', not writer), *specs]
        if pairing:
            actual.append(('pair', '/pair-grant', not writer))
            if writer:
                actual.append(('signed', '/signed', True))
        for role, _, _ in actual:
            self._volume(d, role)
        wire = self._wire(req)
        # Named helpers are short lived and auto-remove. The only persistent operations
        # are in the root-owned journal; a lost CLI response never authorizes a retry.
        caps = ('--cap-add=CHOWN',) if init else ()
        network = 'container:' + self._binding['relay_id'] if writer else 'none'
        return d.obj('run', '--rm', '-i', *BASE_ARGS, *caps, '--network=' + network,
                     *self._label_args('pair-helper' if pairing else 'helper'), *self._mounts(actual),
                     self._binding['image_id'], mode, raw=wire, code=code, peer=True,
                     **({'timeout': 70} if writer else {}))

    @staticmethod
    def _wire(req):
        try:
            payload = canon(req).encode('utf-8')
        except (TypeError, ValueError, RecursionError):
            raise Problem(400, 'FORMAT') from None
        need(len(payload) <= 256000, 400, 'SIZE')
        return payload

    def _journal(self, d, req, op, **kw):
        return self._helper(d, 'journal', dict(req, op=op, **kw),
                            (('signed', '/signed', True), ('control', '/control', op == 'status')),
                            code='ACTIVATION_RECONCILE')

    @staticmethod
    def _started(ins):
        return (ins.get('State') or {}).get('StartedAt')

    def _worker(self, d, *, optional=True):
        c = d.obj('container', 'inspect', self._name, allow_missing=optional, code='DOCKER_CONTAINER')
        if c is None:
            return None
        self._verify_worker(c)
        return c

    def _verify_worker(self, c):
        h, conf, st = (c.get(k) or {} for k in ('HostConfig', 'Config', 'State'))
        cmd = conf.get('Cmd')
        need(valid(HEX, c.get('Id')) and c.get('Name') == '/' + self._name and
             c.get('Image') == conf.get('Image') == self._binding['image_id'] and
             self._has_labels(labels(c), 'worker') and not public_ports(c) and not unsafe_host(h) and
             h.get('NetworkMode') == 'container:' + self._binding['relay_id'] and
             h.get('ReadonlyRootfs') is True and h.get('Init') is True and
             set(h.get('CapDrop') or ()) == {'ALL'} and
             {x.removeprefix('CAP_') for x in (h.get('CapAdd') or ())} == {'SETUID', 'SETGID'} and
             set(h.get('SecurityOpt') or ()) == {'no-new-privileges:true'} and
             (h.get('LogConfig') or {}).get('Type') == 'none' and (h.get('RestartPolicy') or {}).get('Name') == 'no' and
             h.get('IpcMode') == 'private' and h.get('CgroupnsMode') == 'private' and h.get('PidsLimit') == 128 and
             h.get('Ulimits') == [{'Name': 'core', 'Hard': 0, 'Soft': 0}] and
             not h.get('AutoRemove') and not h.get('Tmpfs') and not h.get('GroupAdd') and
             conf.get('User') == '0:0' and conf.get('Entrypoint') == list(ENTRY) and
             set(conf.get('Env') or ()) == {'PATH=/usr/bin:/bin', 'LANG=C.UTF-8', 'HOME=/state'} and
             not conf.get('OpenStdin') and not conf.get('Tty') and (conf.get('Healthcheck') or {}).get('Test') == ['NONE'] and
             type(cmd) is list and len(cmd) == 2 and cmd[0] == 'launch' and type(cmd[1]) is str and
             re.fullmatch('[a-f0-9]{32}', cmd[1]) and c.get('RestartCount') == 0 and
             not st.get('Paused') and not st.get('Restarting'), 409, 'DOCKER_CONTAINER_DRIFT')
        want = {p: (self._vol[k], not ro) for k, p, ro in self._worker_specs()}
        mounts = c.get('Mounts') or []
        need(len(mounts) == len(want) and {m.get('Destination'): (m.get('Name'), m.get('RW')) for m in mounts} == want and
             all(m.get('Type') == 'volume' and m.get('Driver') == 'local' for m in mounts), 409, 'DOCKER_CONTAINER_DRIFT')
        return c

    @staticmethod
    def _worker_specs():
        return [('boot', '/boot-data', True), ('signed', '/signed', True), ('control', '/control', False), ('state', '/state', False)]

    def _scope_users(self, d, c):
        # Reject duplicate scoped workers and any unexpected consumers of this seat's volumes.
        # The operator who owns the donor must reserve its isolated namespace to this seat.
        args = [v for k, val in self._prefix.items() for v in ('--filter', 'label=' + k + '=' + val)]
        ids = self._listed(d, *args, '--filter', 'label=' + LABEL + 'role=worker')
        need(ids == ({c['Id']} if c else set()), 409, 'DOCKER_CONTAINER_DRIFT')
        for role in self._vol:
            ids = self._listed(d, '--filter', 'volume=' + self._vol[role])
            if ids:
                need(role != 'pair' and c and ids == {c['Id']}, 409, 'DOCKER_VOLUME_IN_USE')

    @staticmethod
    def _listed(d, *args):
        raw = d.exec('container', 'ls', '-aq', '--no-trunc', *args, code='DOCKER_CONTAINER').splitlines()
        need(all(re.fullmatch(b'[a-f0-9]{64}', i) for i in raw), 503, 'DOCKER_CONTAINER')
        return {i.decode('ascii') for i in raw}

    def _current(self, c, j, relay_at):
        need(j.get('phase') == 'requested' and c and c['Id'] == j.get('container_id') and
             c['Config']['Cmd'][1] == j.get('generation') and self._started(c) == j.get('started_at') and
             j.get('relay_at') == relay_at, 409, 'DOCKER_CONTAINER_DRIFT')

    def _new(self, d, req, gen, relay_at):
        code = 'ACTIVATION_RECONCILE'
        d.check()
        need(self._safety(d) == relay_at and not self._worker(d), 409, code)
        self._scope_users(d, None)
        for role in self._vol:
            self._volume(d, role)
        raw = d.exec('create', *BASE_ARGS, '--init', '--name', self._name,
                     '--network=container:' + self._binding['relay_id'], *self._label_args('worker'),
                     *self._mounts(self._worker_specs()), self._binding['image_id'], 'launch', gen, code=code)
        ident = raw.strip().decode('ascii', 'replace')
        need(valid(HEX, ident), 503, code)
        c = self._worker(d, optional=False)
        need(c['Id'] == ident and c['Config']['Cmd'] == ['launch', gen] and c['State']['Status'] == 'created', 409, code)
        self._scope_users(d, c)
        self._journal(d, req, 'arm', generation=gen, container_id=ident)
        d.check()
        need(self._safety(d) == relay_at, 409, code)
        d.exec('start', ident, code=code)
        c = self._worker(d, optional=False)
        need(c['Id'] == ident and c['State']['Running'] and self._started(c) not in (None, '', '0001-01-01T00:00:00Z'), 409, code)
        rec = self._journal(d, req, 'complete', generation=gen, container_id=ident, started_at=self._started(c))
        c = self._worker(d, optional=False)
        self._current(c, rec, self._safety(d))
        return ident

    def describe(self, target, revision, sha):
        req = self._request(target, revision, sha)
        with gate(self._seat):
            d = Desktop(self._binding['engine_id'])
            relay_at = self._safety(d)
            exists = self._volumes(d)
            c = self._worker(d)
            self._scope_users(d, c)
            ready = exists and (not self._targeted or self._pair_ready(d, req, allow_unpaired=not c))
            j = self._journal(d, req, 'status') if ready else {}
            # A correctly scoped pending container identity is still useful for manual
            # reconciliation. It cannot establish online state or authorize replay.
            state = 'pending_reconcile' if j else 'not_started'
            if j.get('phase') == 'requested':
                try:
                    self._current(c, j, relay_at)
                    state = 'start_requested'
                except Problem:
                    pass
            need(not c or j, 409, 'DOCKER_CONTAINER_DRIFT')
            return dict(container_id=c['Id'] if c else None, state_volume=self._vol['state'],
                        image_id=self._binding['image_id'], state=state)

    def departure_snapshot(self, target, revision, sha, *, computer, room, expected_public):
        """Read-only observation of the original targeted worker; not a permit."""
        need(self._targeted, 409, 'DOCKER_DEPARTURE_UNSUPPORTED')
        need(type(target) is dict and all(valid(IDENT, k) and valid(IDENT, v) for k, v in target.items()) and
             valid(HEX, sha), 409, 'TARGET_MISMATCH')
        req = self._request(target, revision, sha)
        need(valid(IDENT, computer) and valid(IDENT, room) and valid(HEX, expected_public), 409, 'DEPARTURE_BINDING')
        with gate(self._seat):
            return observe(self, Desktop(self._binding['engine_id']), req, computer=computer, room=room, expected_public=expected_public)

    def freeze_departure_resources(self,snapshot,*,expected_public):
        """Return exact host-private pre-stop evidence; no web/CLI route, grant or file write."""
        need(self._targeted and valid(HEX,expected_public) and type(snapshot) is dict and
             set(snapshot)=={'deployment','container_id','image_id','generation','resources_sha256'},409,'DEPARTURE_BINDING')
        dep=snapshot['deployment'];need(type(dep) is dict and set(dep)==set(TARGET)|{'revision','digest','computer','room'} and
            valid(IDENT,dep['computer']) and valid(IDENT,dep['room']),409,'DEPARTURE_BINDING')
        req=self._request({k:dep[k] for k in TARGET},dep['revision'],dep['digest'])
        with gate(self._seat):
            facts,raw=observe(self,Desktop(self._binding['engine_id']),req,computer=dep['computer'],room=dep['room'],expected_public=expected_public,private_inventory=True)
            need(canon(facts)==canon({k:v for k,v in snapshot.items() if k!='deployment'}),409,'DOCKER_DEPARTURE_CHANGED')
            return raw

    def stopped_reader(self, snapshot, *, expected_public):
        """Host-only observe_stopped callback. Never stop, sign or infer native write exclusion."""
        binding=self._binding
        need(self._targeted and valid(HEX,expected_public),409,'DEPARTURE_BINDING')
        need(type(snapshot) is dict and set(snapshot)=={'deployment','container_id','image_id','resources_sha256','generation'},409,'DEPARTURE_BINDING')
        dep=snapshot['deployment'];need(type(dep) is dict and set(dep)==set(TARGET)|{'revision','digest','computer','room'},409,'DEPARTURE_BINDING')
        req=self._request({k:dep[k] for k in TARGET},dep['revision'],dep['digest']); computer,room=dep['computer'],dep['room']
        need(valid(IDENT,computer) and valid(IDENT,room) and valid(HEX,snapshot['container_id']) and
             snapshot['image_id']==binding['image_id'] and valid(HEX,snapshot['resources_sha256']) and
             type(snapshot['generation']) is str and re.fullmatch('[a-f0-9]{32}',snapshot['generation']),409,'DEPARTURE_BINDING')
        pinned={k:snapshot[k] for k in ('container_id','image_id','generation','resources_sha256')}
        def read(cid):
            need(type(cid) is str and cid==pinned['container_id'],409,'DOCKER_DEPARTURE_CHANGED')
            with gate(self._seat):
                actual=observe(self,Desktop(binding['engine_id']),req,computer=computer,room=room,expected_public=expected_public,stopped_id=cid)
                need(all(actual[k]==v for k,v in pinned.items()),409,'DOCKER_DEPARTURE_CHANGED');return actual
        return read

    def _pair_ready(self, d, req, *, allow_unpaired=False):
        proof = self._helper(d, 'pair_ready', dict(req, owner=self._binding['pair_owner']), code=PAIR_ERROR)
        if allow_unpaired and proof == {'paired': False}:
            return False
        need(proof == {'paired': True}, 409, PAIR_ERROR)
        return True

    def _pair_call(self, d, op, req, payload, c, relay_at):
        need(self._volumes(d), 409, 'NOT_APPROVED')
        if op == 'pair':
            need(not c, 409, PAIR_ERROR)
            d.check()
            need(self._safety(d) == relay_at, 409, PAIR_ERROR)
        owner = self._binding['pair_owner']
        receipt = self._helper(d, op, dict(payload, owner=owner), code=PAIR_ERROR)
        ticket = payload['ticket']
        need(type(ticket) is dict, 409, PAIR_ERROR)
        fixed = dict(req, format='de-paired/1', owner=owner, request_id=ticket.get('request_id'))
        need(set(receipt) == set(fixed) | {'computer', 'room'} and
             all(type(receipt[k]) is type(v) and receipt[k] == v for k, v in fixed.items()) and
             type(fixed['request_id']) is str and re.fullmatch('[a-f0-9]{32}', fixed['request_id']) and
             all(valid(IDENT, receipt.get(k)) for k in ('computer', 'room')), 409, PAIR_ERROR)
        return receipt

    def call(self, op, target, revision, sha, **fields):
        req = self._request(target, revision, sha)
        if type(op) is str and (op.startswith('retire') or op.startswith('pair') and not self._targeted):
            raise Problem(409, 'DOCKER_PAIR_UNSUPPORTED' if op.startswith('pair') else 'DOCKER_RETIRE_UNSUPPORTED')
        allowed = FIELDS | PAIR_FIELDS if self._targeted else FIELDS
        need(type(op) is str and op in allowed and set(fields) == allowed[op], 400, 'FORMAT')
        payload = dict(req, op=op, **fields)
        self._wire(payload)
        with gate(self._seat):
            d = Desktop(self._binding['engine_id'])
            relay_at = self._safety(d)
            c = self._worker(d)
            self._scope_users(d, c)
            if op in PAIR_FIELDS:
                return self._pair_call(d, op, req, payload, c, relay_at)
            if op == 'authorize':
                if self._targeted:
                    need(not c, 409, PAIR_ERROR)
                    approval = dict(req, public=fields['public'], owner=self._binding['pair_owner'])
                    proof = self._helper(d, 'pair_approve', approval, code='PAIR_APPROVAL')
                    need(proof == {'approved': True}, 409, 'PAIR_APPROVAL')
                else:
                    boot = self._helper(d, 'boot_check', req)
                    need(boot.get('public') == fields['public'], 409, 'BOOT_BINDING')
                self._volumes(d, create=True)
                if not c:
                    self._helper(d, 'init_unpaired' if self._targeted else 'init', req,
                                 [('signed', '/signed', False), ('control', '/control', False),
                                  ('state', '/state', False)], init=True)
                if self._targeted:
                    return self._helper(d, 'authorize_unpaired', payload, [('signed', '/signed', False)])
            exists = self._volumes(d)
            if op == 'presence' and (not exists or self._targeted and not c):
                return {'im_online': None}
            need(exists, 409, 'NOT_APPROVED')
            if self._targeted:
                self._pair_ready(d, req)
            if op in ('authorize', 'apply', 'inspect'):
                # Once a lifecycle is claimed, no receiver mutation is necessary or safe.
                if op != 'inspect':
                    need(not self._journal(d, req, 'status') and not c, 409, 'ACTIVATION_RECONCILE')
                return self._helper(d, 'receiver', payload, [('signed', '/signed', op == 'inspect')])
            if op == 'activate':
                gen = secrets.token_hex(16)
                j = self._journal(d, req, 'claim_activate', generation=gen, relay_at=relay_at, **fields)
                if j.get('phase') == 'requested':
                    self._current(c, j, relay_at)
                else:
                    need(not c and j.get('phase') == 'pending' and j.get('generation') == gen, 409, 'ACTIVATION_RECONCILE')
                    self._new(d, req, gen, relay_at)
                return dict(state='start_requested', digest=sha)
            j = self._journal(d, req, 'status')
            if not c or not c['State']['Running'] or j.get('phase') != 'requested':
                return {'im_online': None}
            self._current(c, j, relay_at)
            b = self._helper(d, 'boot_check', req)
            proof = d.obj('exec', '-i', '--user=65534:65534', c['Id'], *ENTRY, 'presence',
                          raw=self._wire(dict(req, computer=b['computer'], room=b['room'])), code='DOCKER_PRESENCE')
            self._current(self._worker(d), j, self._safety(d))
            return proof

    def replace(self, target, revision, sha, expected_id):
        req = self._request(target, revision, sha)
        need(valid(HEX, expected_id), 400, 'DOCKER_EXPECTED_ID')
        with gate(self._seat):
            d = Desktop(self._binding['engine_id'])
            relay_at = self._safety(d)
            need(self._volumes(d), 409, 'NOT_APPROVED')
            c = self._worker(d)
            need(c and c['Id'] == expected_id, 409, 'DOCKER_EXPECTED_ID')
            self._scope_users(d, c)
            if self._targeted:
                self._pair_ready(d, req)
            j = self._journal(d, req, 'status')
            self._current(c, j, relay_at)
            gen = secrets.token_hex(16)
            self._journal(d, req, 'claim_replace', generation=gen, old_id=expected_id,
                          started_at=self._started(c), relay_at=relay_at)
            # Everything after this point is one-way; no retry or automatic cleanup
            # can be authorized by an uncertain Docker command result.
            d.check()
            need(self._safety(d) == relay_at, 409, 'DOCKER_REPLACE_RECONCILE')
            fresh = self._worker(d, optional=False)
            self._current(fresh, j, relay_at)
            if fresh['State']['Running']:
                d.exec('stop', '--timeout=8', expected_id, timeout=18, code='DOCKER_REPLACE_RECONCILE')
            stopped = self._verify_worker(d.obj('container', 'inspect', expected_id, code='DOCKER_REPLACE_RECONCILE'))
            need(stopped['Id'] == expected_id and not stopped['State']['Running'] and
                 stopped['State']['Status'] == 'exited' and self._started(stopped) == j['started_at'], 409, 'DOCKER_REPLACE_RECONCILE')
            d.exec('rm', expected_id, code='DOCKER_REPLACE_RECONCILE')  # never force and never remove volumes
            need(d.obj('container', 'inspect', expected_id, allow_missing=True, code='DOCKER_REPLACE_RECONCILE') is None,
                 409, 'DOCKER_REPLACE_RECONCILE')
            ident = self._new(d, req, gen, relay_at)
            return dict(old_id=expected_id, container_id=ident, digest=sha, state='start_requested')
