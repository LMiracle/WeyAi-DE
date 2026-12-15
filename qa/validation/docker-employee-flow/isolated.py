"""Own only unique, verified resources on local Docker Desktop. No compose/env files."""
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import time

CTX = 'desktop-linux'
RUN_LABEL = 'qa.weyai.de.docker-employee-flow'
PREFIX = 'com.weyai.de.'
HEX = r'[0-9a-f]{64}'
IM = 'sha256:e06b554e40ed2bc91abea636478ab760911b5d1d8ad10d9335019a4bedd3510e'
RELAY = 'sha256:77262629b92463a917a160877f2a20212455866052a78536ef411f1cf2ad8d6d'
ROOT = Path(__file__).resolve().parents[3]


def need(ok, code):
    if not ok:
        raise RuntimeError(code)


def wait(probe, label, timeout=60):
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        value = probe()
        if value:
            return value
        time.sleep(.6)
    raise RuntimeError(label)


class Engine:
    def __init__(self):
        self.run_id = 'weyde-qa-' + secrets.token_hex(12)
        self.proc_env = {k: os.environ[k] for k in ('SystemRoot', 'PATH', 'WINDIR', 'USERPROFILE', 'LOCALAPPDATA', 'APPDATA', 'PATHEXT') if k in os.environ}
        self.cli = ['docker', '--context', CTX]
        # Explicitly require the local named pipe, even when the context name matches.
        pipe = self.raw('context', 'inspect', CTX, '--format', '{{.Endpoints.docker.Host}}').decode().strip()
        need(pipe == 'npipe:////./pipe/dockerDesktopLinuxEngine', 'NOT_LOCAL_DESKTOP_PIPE')
        info = self.raw('info', '--format', '{{.ID}} {{.OSType}} {{.Architecture}}').decode().split()
        need(len(info) == 3 and info[1:] == ['linux', 'x86_64'], 'LOCAL_LINUX_AMD64_REQUIRED')
        self.id = info[0]
        self.old = self.inventory()
        self.old_volumes = set(self.raw('volume','ls','-q').decode().split())
        self.volumes = {}
        self.containers = {}
        self.instance_labels = {}
        self.product_names = {}
        self.product_labels = {}
        need(not self.owned_ids() and not self.owned_volumes(), 'RUN_COLLISION')

    def raw(self, *args, data=None, timeout=35, optional=False):
        # Arguments and raw Docker errors can include sensitive data; never print them.
        result = subprocess.run(self.cli + list(args), cwd=ROOT, env=self.proc_env,
                                input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
        if result.returncode:
            if optional:
                selectors = (('container','inspect'),('volume','inspect'))
                if args[:2] not in selectors:
                    return None
                msg = result.stderr.decode(errors='replace').strip()
                absent = ('Error response from daemon: No such container: ', 'Error: No such container: ',
                          'Error response from daemon: no such volume: ', 'Error: No such volume: ')
                if msg in {prefix+args[-1] for prefix in absent} | {'Error response from daemon: get '+args[-1]+': no such volume'}:
                    return None
            raise RuntimeError('DOCKER_' + '_'.join(args[:2] if args[0] in ('image','volume','container','context') else args[:1]).upper().replace('-', '_'))
        return result.stdout

    def image(self, value):
        need(re.fullmatch(r'sha256:' + HEX, value), 'EXACT_LOCAL_IMAGE_ID_REQUIRED')
        actual = self.raw('image', 'inspect', '--format', '{{.Id}} {{.Os}} {{.Architecture}} {{json (index .Config "Volumes")}}', value).decode().strip()
        need(actual in (value + ' linux amd64 null', value + ' linux amd64 {}'), 'IMAGE_PLATFORM_OR_ANON_VOLUMES')
        return value

    def inventory(self):
        # Read only IDs and state; do not read environment, logs or files of shared containers.
        fmt = '{{.Id}} {{.State.Status}} {{.State.StartedAt}} {{with index .State "Health"}}{{.Status}}{{else}}none{{end}}'
        for _ in range(3):
            ids = self.raw('container', 'ls', '-aq', '--no-trunc').decode().split()
            if not ids:
                return {}
            try:
                raw = self.raw('container','inspect','--format',fmt,*ids)
            except RuntimeError:
                raw = None
            if raw:
                rows = {r.split()[0]:r.split()[1:] for r in raw.decode().splitlines()}
                if rows.keys() == set(ids):
                    return rows
            time.sleep(.3)
        raise RuntimeError('DOCKER_INVENTORY_RACE')

    def owned_ids(self):
        return self.raw('container', 'ls', '-aq', '--no-trunc', '--filter', 'label=' + RUN_LABEL + '=' + self.run_id).decode().split()

    def owned_volumes(self):
        return self.raw('volume', 'ls', '-q', '--filter', 'label=' + RUN_LABEL + '=' + self.run_id).decode().split()

    def name(self, suffix):
        return self.run_id + '-' + suffix

    def labels(self, role=None):
        out = {RUN_LABEL: self.run_id}
        if role:
            out.update(self.instance_labels)
            out[PREFIX + 'role'] = role
        return out

    @staticmethod
    def label_args(labels):
        return [arg for k,v in labels.items() for arg in ('--label', f'{k}={v}')]

    def inspect(self, cid, *, optional=False):
        need(re.fullmatch(HEX, cid) and cid not in self.old, 'NOT_PRIVATE_FULL_ID')
        # Deliberately exclude env, argv, logs and healthcheck output.
        fields = ['.Id', '.Name', '.Image', '.Config.Labels', '.HostConfig.NetworkMode', '.HostConfig.PortBindings', '.Mounts', '.State.Running', '.State.StartedAt', '.State.ExitCode']
        raw = self.raw('container', 'inspect', '--format', ' '.join('{{json ' + x + '}}' for x in fields), cid, optional=optional)
        if raw is None:
            return None
        line = raw.decode().strip()
        decoder = json.JSONDecoder()
        facts = []
        for _ in fields:
            v, i = decoder.raw_decode(line)
            facts.append(v)
            line = line[i:].lstrip()
        keys = ['id','name','image','labels','network','ports','mounts','running','started_at','exit_code']
        rec = dict(zip(keys, facts))
        need(rec['id'] == cid and not rec['ports'], 'CONTAINER_ID_OR_PORTS')
        return rec

    def volume(self, suffix, role=None):
        name = self.name(suffix)
        need(self.raw('volume', 'inspect', '--format', '{{.Name}}', name, optional=True) is None, 'VOLUME_NAME_COLLISION')
        labels = self.labels(role)
        self.volumes[name] = labels
        need(self.raw('volume', 'create', *self.label_args(labels), name).decode().strip() == name, 'OWNED_VOLUME_CREATE')
        self.check_volume(name)
        return name

    def check_volume(self, name):
        got = json.loads(self.raw('volume', 'inspect', '--format', '{{json .Labels}}', name))
        need(got == self.volumes[name], 'NOT_PRIVATE_VOLUME')

    @staticmethod
    def mount(vol, path, ro=False):
        return ['--mount', f'type=volume,src={vol},dst={path},volume-nocopy' + (',readonly' if ro else '')]

    def create(self, suffix, image, args, command, *, role=None, network='none', labels=None):
        name = self.name(suffix)
        labels = self.labels(role) if labels is None else labels
        cid = self.raw('create','--name',name,'--pull','never','--platform','linux/amd64','--network',network,
                       '--read-only','--cap-drop','ALL','--security-opt','no-new-privileges', '--ulimit','core=0:0',
                       *self.label_args(labels), *args, image, *command).decode().strip()
        self.containers[cid] = labels
        got = self.inspect(cid)
        need(got['labels'] == labels and got['image'] == image and got['network'] == network and not got['running'], 'PRIVATE_CREATE_READBACK')
        return cid

    def check_container(self, cid):
        rec = self.inspect(cid, optional=True)
        if rec:
            need(cid in self.containers and rec['labels'] == self.containers[cid], 'NOT_PRIVATE_CONTAINER')
        return rec

    def exec(self, cid, *args, data=None, optional=False, timeout=25):
        need(self.check_container(cid), 'PRIVATE_EXEC')
        return self.raw('exec', *(['-i'] if data is not None else []), cid, *args, data=data, timeout=timeout, optional=optional)

    def adopt(self, cid, image, relay, boot, instance):
        rec = self.inspect(cid)
        need(rec['image'] == image and rec['network'] == 'container:' + relay and
             all(rec['labels'].get(k) == v for k,v in self.instance_labels.items()) and
             any(m.get('Name') == boot and m.get('Type') == 'volume' for m in rec['mounts']) and
             rec['labels'].get(PREFIX+'instance') == instance and rec['labels'] == self.product_labels.get('worker') and
             rec['name'] == '/'+self.product_names['worker'], 'NOT_AUTHORIZED_EMPLOYEE_CONTAINER')
        self.containers[cid] = rec['labels']
        return rec

    def reserve_product(self, binding):
        key = hashlib.sha256(json.dumps([binding[k] for k in ('engine_id','tenant','employee','instance')], separators=(',',':')).encode()).hexdigest()
        base = 'weyde-' + key[:32]
        names = {r:base+'-'+r for r in ('signed','state','control')} | {'worker':base}
        labels = self.instance_labels | {PREFIX+k:str(binding[k]) for k in ('workspace','host','engine_id','image_id','relay_id','revision','digest')}
        for role in ('signed','state','control'):
            name = names[role]
            need(name not in self.old_volumes and self.raw('volume','inspect','--format','{{.Name}}',name,optional=True) is None, 'PRODUCT_VOLUME_COLLISION')
        need(self.raw('container','inspect','--format','{{.Id}}',base,optional=True) is None,'PRODUCT_NAME_COLLISION')
        self.product_names = names
        self.product_labels = {r:labels | {PREFIX+'role':r} | ({PREFIX+'image':'employee-v1'} if r in ('worker','helper') else {})
                               for r in ('signed','state','control','worker','helper')}

    def collect_product(self):
        if not self.product_names:
            return
        filters = [a for k,v in self.instance_labels.items() for a in ('--filter',f'label={k}={v}')]
        ids = self.raw('container','ls','-aq','--no-trunc',*filters).decode().split()
        for cid in ids:
            if cid in self.containers or cid in self.old:
                continue
            rec = self.inspect(cid,optional=True)
            if rec is None:
                continue
            role = rec['labels'].get(PREFIX+'role')
            need(role in ('worker','helper') and rec['labels'] == self.product_labels[role] and
                 (role!='worker' or rec['name']=='/'+self.product_names['worker']), 'PRODUCT_CLEANUP_NOT_OWNED')
            self.containers[cid] = rec['labels']
        for role in ('signed','state','control'):
            name = self.product_names[role]
            if self.raw('volume','inspect','--format','{{.Name}}',name,optional=True) is not None:
                self.volumes[name] = self.product_labels[role]
                self.check_volume(name)

    def remove(self, cid):
        if self.check_container(cid) is not None:
            self.raw('container', 'rm', '-f', cid, timeout=35)
            need(self.inspect(cid, optional=True) is None, 'PRIVATE_CONTAINER_STILL_EXISTS')

    def cleanup(self):
        # An interrupted Docker create can lose its response: only recover the
        # exact per-run random label, never glob by project or name prefix.
        for cid in self.owned_ids():
            if cid not in self.containers:
                rec = self.inspect(cid)
                need(rec['labels'].get(RUN_LABEL) == self.run_id, 'NOT_PRIVATE_RUN_LABEL')
                self.containers[cid] = rec['labels']
        failures = []
        try:
            self.collect_product()
        except Exception:
            failures.append('product_label_verification')
        for cid in reversed(self.containers):
            try:
                self.remove(cid)
            except Exception:
                failures.append(cid)
        for vol in reversed(self.volumes):
            try:
                if self.raw('volume','inspect','--format','{{.Name}}',vol,optional=True) is not None:
                    self.check_volume(vol)
                    self.raw('volume','rm',vol)
            except Exception:
                failures.append(vol)
        final = self.inventory()
        before = self.old
        final_volumes=set(self.raw('volume','ls','-q').decode().split())
        return {'initial': before, 'final': {cid: final.get(cid) for cid in before},
                'shared_unchanged': all(final.get(cid) == state for cid,state in before.items()),
                'shared_volume_ids_unchanged': self.old_volumes <= final_volumes,
                'remaining_labeled': self.owned_ids() + self.owned_volumes() + [x for x in self.volumes if x in final_volumes], 'cleanup_failures': failures}
