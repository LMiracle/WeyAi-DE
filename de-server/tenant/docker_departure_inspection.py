"""Read-only Docker departure evidence. This module does not issue an action grant."""
from datetime import datetime, timezone
import time
import re
import json

from docker_runtime_docker import BASE_ARGS, ENTRY, HEX, LABEL, VOLUME
from store import Problem, canon, digest, need

CHANGED = 'DOCKER_DEPARTURE_CHANGED'
WORKER = 'DOCKER_CONTAINER_DRIFT'
VOLUME_ERROR = 'DOCKER_VOLUME'
PAIR_ERROR = 'PAIR_RECONCILE_REQUIRED'
JOURNAL_FIELDS = {'phase', 'container_id', 'generation', 'started_at', 'relay_at', 'old_id'}
FILES = {'onboarding-config.json', 'resources.json', 'SOUL.md', 'AGENT.md', 'MEMORY.md', 'rules.md'}
ROLES = {'boot', 'pair', 'signed', 'control', 'state'}
TIMESTAMP = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}'
                       r'(?:\.[0-9]{1,9})?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])').fullmatch
DOCKER_ROOT = re.compile(rb'(?:/[A-Za-z0-9_-][A-Za-z0-9_.-]*)+\r?\n?').fullmatch


def pinned_time(value):
    if type(value) is not str or not TIMESTAMP(value):
        return False
    try:
        # Validate the date, retain the raw instant spelling (including nanoseconds) for identity.
        return datetime.fromisoformat(value).year > 1
    except ValueError:
        return False


def running(c, code):
    s = c['State']
    need(s.get('Status') == 'running' and s.get('Running') is True and s.get('Paused') is False and
         s.get('Restarting') is False and s.get('Dead') is False and pinned_time(s.get('StartedAt')) and
         type(c.get('RestartCount')) is int and c['RestartCount'] == 0, 409, code)
    return s['StartedAt']


def listed(d, *filters):
    raw = d.exec('container', 'ls', '-aq', '--no-trunc', *filters, code='DOCKER_CONTAINER').splitlines()
    need(all(re.fullmatch(rb'[a-f0-9]{64}', ident) for ident in raw) and len(raw) == len(set(raw)), 503, 'DOCKER_CONTAINER')
    return {ident.decode('ascii') for ident in raw}


def scope_members(t, d, worker, relay):
    scoped = [arg for k, v in t._prefix.items() for arg in ('--filter', f'label={k}={v}')]
    for role, ident, code in (('worker', worker, WORKER), ('relay', relay, 'DOCKER_RELAY')):
        need(listed(d, *scoped, '--filter', f'label={LABEL}role={role}') == {ident}, 409, code)
    for role, name in t._vol.items():
        need(listed(d, '--filter', 'volume=' + name) == (set() if role == 'pair' else {worker}),
             409, 'DOCKER_VOLUME_IN_USE')


# Inventory is private. Do not request container config, bind options, env, healthchecks,
# logs, or whole inspection objects for other seats. Never return their paths or IDs.
_MOUNT_ROWS = ('[{{json .Id}},[{{range $i,$m := .Mounts}}{{if $i}},{{end}}'
               '[{{json $m.Type}},{{json (or (index $m "Name") "")}},'
               '{{json (or (index $m "Source") "")}},{{json $m.Destination}}]{{end}}]]')
_CENSUS = 'DOCKER_VOLUME_CENSUS'
_OVERLAP = 'DOCKER_VOLUME_OVERLAP'


def _path_parts(path):
    need(type(path) is str and path.startswith('/') and len(path) <= 4096 and
         not any(ord(c) < 32 for c in path),409,_CENSUS)
    parts = () if path == '/' else tuple(path[1:].split('/'))
    need(not any(s in ('', '.', '..') for s in parts),409,_CENSUS)
    return parts


def check_mount_census(d, worker_id, volumes, expected_mounts):
    """Observe Docker-visible lexical path overlap. Not a filesystem identity or a writer fence."""
    need(type(worker_id) is str and HEX(worker_id) and set(volumes)==ROLES and
         set(expected_mounts)==ROLES-{'pair'},409,_CENSUS)
    roots = {role:_path_parts(v['source']) for role,v in volumes.items()}
    need(len(set(roots.values()))==len(roots) and all(roots.values()),409,_CENSUS)
    before = sorted(listed(d))
    need(worker_id in before and len(before)<=2048,409,_CENSUS)
    seen_roles=set(); unresolved=False
    for start in range(0,len(before),32):
        ids=before[start:start+32]; found=set()
        raw=d.exec('container','inspect','--format',_MOUNT_ROWS,*ids,code=_CENSUS)
        try:
            for line in raw.splitlines():
                item=json.loads(line)
                need(type(item) is list and len(item)==2 and type(item[0]) is str and item[0] in ids and
                     item[0] not in found and type(item[1]) is list and len(item[1])<=1024,409,_CENSUS)
                cid,rows=item; found.add(cid)
                for row in rows:
                    need(type(row) is list and len(row)==4 and all(type(s) is str for s in row),409,_CENSUS)
                    kind,name,source,dest=row
                    if kind=='tmpfs' and not name and not source:continue
                    need(kind in ('bind','volume'),409,_CENSUS)
                    try:
                        parts=_path_parts(source)
                    except Problem:
                        # Desktop can expose host-specific sources that are not daemon POSIX paths.
                        # Never certify a clear inventory in that case. Still detect any definite
                        # overlap elsewhere without revealing the other mount or its owner.
                        unresolved=True
                        continue
                    for role,root in roots.items():
                        overlap=parts[:len(root)]==root or root[:len(parts)]==parts
                        if not overlap and not (kind=='volume' and name==volumes[role]['name']):continue
                        need(cid==worker_id and role in expected_mounts and role not in seen_roles and
                             kind=='volume' and name==volumes[role]['name'] and parts==root and
                             dest==expected_mounts[role]['destination'],409,_OVERLAP)
                        seen_roles.add(role)
        except (UnicodeError, json.JSONDecodeError, RecursionError):
            raise Problem(409,_CENSUS) from None
        need(found==set(ids),409,_CENSUS)
    need(sorted(listed(d))==before and not unresolved and seen_roles==set(expected_mounts),409,_CENSUS)


def volume_facts(t, d):
    need(set(t._vol) == ROLES and all(type(n) is str and VOLUME(n) for n in t._vol.values()) and
         len(set(t._vol.values())) == len(ROLES), 409, VOLUME_ERROR)
    # --mount type=volume could create an empty volume if it disappeared after inspect.
    # Derive and verify the backing path in the pinned daemon's Linux data root instead.
    raw_root = d.exec('info', '--format', '{{.DockerRootDir}}', code=VOLUME_ERROR)
    need(DOCKER_ROOT(raw_root), 409, VOLUME_ERROR)
    root = raw_root.rstrip(b'\r\n').decode('ascii')
    facts = {}
    for role, name in t._vol.items():
        v = d.obj('volume', 'inspect', name, code=VOLUME_ERROR)
        owned = v.get('Labels')
        need(type(owned) is dict and t._has_labels(owned, role) and
             all(k not in owned or owned[k] == val for k, val in t._owned.items()) and
             v.get('Name') == name and v.get('Driver') == v.get('Scope') == 'local' and
             ('Options' in v and v['Options'] in (None, {})) and pinned_time(v.get('CreatedAt')) and
             v.get('Mountpoint') == f'{root}/volumes/{name}/_data', 409, VOLUME_ERROR)
        facts[role] = dict(name=name, driver='local', scope='local', created_at=v['CreatedAt'],
                           source=v['Mountpoint'], owner={k: owned[k] for k in t._labels(role) | t._owned if k in owned})
    return facts


def worker_mounts(t, c, vols):
    """Cross-check declared mount options against the effective mount and the owned volume."""
    decl = c['HostConfig'].get('Mounts')
    effective = c['Mounts']
    specs = t._worker_specs()
    need(type(decl) is list and len(decl) == len(specs) and all(type(m) is dict for m in decl), 409, WORKER)
    declared = {m.get('Target'): m for m in decl}
    actual = {m['Destination']: m for m in effective}  # _verify_worker checks type/driver/name/count.
    need(set(declared) == set(actual), 409, WORKER)
    facts = {}
    for role, path, ro in specs:
        m, config, v = actual[path], declared[path], vols[role]
        options = config.get('VolumeOptions')
        need(config.get('Type') == 'volume' and config.get('Source') == v['name'] and
             config.get('ReadOnly', False) is ro and type(options) is dict and options.get('NoCopy') is True and
             set(options) == {'NoCopy'} and
             set(config) <= {'Type', 'Source', 'Target', 'ReadOnly', 'VolumeOptions'} and
             m.get('Source') == v['source'] and m.get('RW') is (not ro), 409, WORKER)
        facts[role] = dict(destination=path, readonly=ro, nocopy=True)
    return facts


def utc_time_key(value, code=WORKER):
    """Order Docker's UTC instants to nanoseconds; never rewrite the identity strings."""
    need(pinned_time(value) and value.endswith('Z'),409,code)
    sec,_,frac = value[:-1].partition('.')
    return sec, frac.ljust(9,'0')


def host_facts(t, d, *, stopped_id=None):
    t._image(d)
    relay = t._relay(d, safety_metadata_only=True)
    relay_at = running(relay, 'DOCKER_RELAY')
    if stopped_id is None:
        c = t._worker(d, optional=False)
        worker_at = running(c, WORKER)
    else:
        c=t._verify_worker(d.obj('container','inspect',stopped_id,code=WORKER));st=c['State']
        need(c['Id']==stopped_id and st.get('Status')=='exited' and
             all(st.get(k) is False for k in ('Running','Restarting','Paused','Dead')) and
             type(st.get('Pid')) is int and st['Pid']==0 and type(c.get('RestartCount')) is int and
             c['RestartCount']==0 and c['HostConfig']['RestartPolicy']['Name']=='no',409,WORKER)
        worker_at=st.get('StartedAt')
        need(utc_time_key(relay_at)<=utc_time_key(worker_at)<utc_time_key(st.get('FinishedAt')),409,WORKER)
    need(c['Id'] != relay['Id'], 409, WORKER)
    scope_members(t, d, c['Id'], relay['Id'])
    vols = volume_facts(t, d)
    mounts = worker_mounts(t, c, vols)
    return c, dict(worker=dict(id=c['Id'], name=c['Name'], image=c['Image'], started_at=worker_at,
                               generation=c['Config']['Cmd'][1], mounts=mounts),
                   relay=dict(id=relay['Id'], started_at=relay_at), volumes=vols)


def probe(t, d, host, mode, req, code):
    # These are the existing immutable seat.py readers. Fixed private/no-network
    # helper, with read-only bind mounts of validated local-volume paths. Unlike
    # Docker named-volume mounts, --mount type=bind cannot implicitly create a
    # deleted volume/path. No relaying, shell, worker exec or arbitrary paths.
    extra = {'journal': (('control', '/control'),),
             'receiver': (('signed', '/signed'),), 'pair_ready': (('pair', '/pair-grant'),),
             'boot_check': ()}
    mounts = [arg for role, dest in (('boot', '/boot-data'), *extra[mode]) for arg in
              ('--mount', f'type=bind,source={host["volumes"][role]["source"]},target={dest},readonly,bind-recursive=disabled')]
    role = 'pair-helper' if mode == 'pair_ready' else 'helper'
    return d.obj('run', '--rm', '-i', *BASE_ARGS, '--network=none', *t._label_args(role), *mounts,
                 t._binding['image_id'], mode, raw=t._wire(req), code=code, peer=True)


def seat_facts(t, d, c, host, req, computer, room):
    j = probe(t, d, host, 'journal', dict(req, op='status'), 'ACTIVATION_RECONCILE')
    # A requested journal for a completed replacement still names its old ID.
    # This first slice does not admit any replacement lineage.
    need(set(j) == JOURNAL_FIELDS and j['old_id'] is None, 409, WORKER)
    t._current(c, j, host['relay']['started_at'])
    b = probe(t, d, host, 'boot_check', req, 'BOOT_BINDING')
    need(set(b) == {'public', 'computer', 'room'} and type(b['public']) is str and HEX(b['public']) and
         b['computer'] == computer and b['room'] == room, 409, 'BOOT_BINDING')
    owner = t._binding['pair_owner']
    pair = probe(t, d, host, 'pair_ready', dict(req, owner=owner), PAIR_ERROR)
    # The existing reader verifies exact owner/approval/attempt, the completed
    # receipt and its boot hash (including signer and computer/room). No ticket.
    need(set(pair) == {'paired'} and pair['paired'] is True, 409, PAIR_ERROR)
    installed = probe(t, d, host, 'receiver', dict(req, op='inspect'), 'TARGET_DRIFT')
    # receiver.inspect verifies exact active SQLite registration and the signed
    # installed leaves under the boot signer; receiver does not emit the key or config.
    files = installed.get('files')
    need(set(installed) == {'target', 'revision', 'config_sha256', 'release_sha256', 'files', 'im_online'} and
         installed['target'] == req['target'] and type(installed['revision']) is int and
         installed['revision'] == req['revision'] and installed['config_sha256'] == req['digest'] and
         installed['im_online'] is None and type(installed['release_sha256']) is str and HEX(installed['release_sha256']) and
         type(files) is dict and set(files) == FILES and all(type(sha) is str and HEX(sha) for sha in files.values()) and
         files['onboarding-config.json'] == req['digest'], 409, 'TARGET_DRIFT')
    return dict(pair_owner=owner, boot=b, release_sha256=installed['release_sha256'], files=files)


def _sample(t,d,req,computer,room,expected_public,stopped_id=None,*,private_inventory=False):
    def read_host():
        c,h=host_facts(t,d,stopped_id=stopped_id)
        return c,h,c['State']['FinishedAt'] if stopped_id else None
    c,host,finished=read_host()
    seat=seat_facts(t,d,c,host,req,computer,room)
    need(seat['boot']['public']==expected_public,409,'DOCKER_DEPARTURE_SIGNER_CHANGED')
    d.check();current,again,finish2=read_host()
    need((again,finish2)==(host,finished),409,CHANGED)
    need(seat_facts(t,d,current,again,req,computer,room)==seat,409,CHANGED)
    d.check();_,latest,finish3=read_host();need((latest,finish3)==(host,finished),409,CHANGED);d.check()
    b=t._binding; w=host['worker']
    resources=dict(req,format='de-docker-departure-resources/1',context=b['context'],engine_id=b['engine_id'],**host,seat=seat)
    raw=canon(resources).encode('utf-8')
    facts=dict(container_id=w['id'],image_id=w['image'],resources_sha256=digest(raw),generation=w['generation'])
    if private_inventory:
        need(stopped_id is None,409,CHANGED)
        check_mount_census(d,w['id'],host['volumes'],w['mounts'])
        return facts,raw
    if stopped_id is not None:
        seconds,ns=divmod(time.time_ns(),1_000_000_000)
        observed_at=datetime.fromtimestamp(seconds,timezone.utc).strftime('%Y-%m-%dT%H:%M:%S')+f'.{ns:09d}Z'
        need(utc_time_key(finished)<utc_time_key(observed_at),409,WORKER)
        facts.update(engine_id=b['engine_id'],relay_id=host['relay']['id'],relay_started_at=host['relay']['started_at'],started_at=w['started_at'],finished_at=finished,observed_at=observed_at,status='exited',running=False,restarting=False,paused=False,dead=False,restart_count=0,restart_policy='no',worker_ids=[w['id']],relay_ids=[host['relay']['id']])
    return facts


def observe(t, d, req, *, computer, room, expected_public, stopped_id=None, private_inventory=False):
    try:
        return _sample(t,d,req,computer,room,expected_public,stopped_id,private_inventory=private_inventory)
    except Problem:raise
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError, RecursionError):
        raise Problem(409,'DOCKER_DEPARTURE_PROOF_INVALID') from None
