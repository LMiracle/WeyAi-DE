"""Independent observers for the private Docker departure scene. No product calls."""
from contextlib import closing
import hashlib
import json
import re
import sqlite3

HEX32 = re.compile(r'[a-f0-9]{32}').fullmatch
HEX64 = re.compile(r'[a-f0-9]{64}').fullmatch
TARGET, SIBLING, OWNER, WORKSPACE = 'A-sales', 'A-finance', 'A-backup', 'A'
ACTOR, VIEWER = 'local-operator', 'departure-qa-viewer'
PAIR_ACTOR = 'test-owner'
EMPTY_MODEL = dict(requests=0, accepted=0, rejected=0)


def need(ok, code):
    if not ok:
        raise RuntimeError(code)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def canon(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


TABLES = {
    'tenants': 'org,workspace,enabled', 'roles': 'org,actor,role',
    'directory': 'org,kind,id,enabled', 'employees': 'org,id,rev',
    'candidates': 'org,id,rev,sha,actor', 'profile_targets': 'org,employee,target,public,username',
    'profile_jobs': 'org,employee,rev,sha,state,observed',
    'runtime_entries': 'org,employee,digest,computer,room,origin',
    'runtime_starts': 'org,employee,digest,actor,request_id,state',
    'docker_hosts': 'org,host,context,engine_id', 'docker_seats': 'org,employee,binding',
    'docker_pair_grants': 'org,employee,engine_id,volume',
    'pair_intents': 'org,employee,digest,revision,target,owner,origin,state,request_id,actor',
    'docker_replacements': 'org,employee,digest,old_id,new_id,actor,state',
    'departures': 'org,employee,request_id,state',
    'docker_departure_requests': 'org,employee,request_id',
}


def control(path):
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True, isolation_level=None)) as db:
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        facts = {table: sorted([list(row) for row in db.execute(f'SELECT {cols} FROM {table}')])
                 for table, cols in TABLES.items()}
    leaves = sorted(p.name for p in path.parent.glob(path.name+'*'))
    need(leaves == [path.name], 'UNEXPECTED_SQLITE_SIDECAR')
    return dict(facts=facts, counts={k:len(v) for k,v in facts.items()}, file_sha256=sha(path.read_bytes()))


# No helper secrets are returned. Inspect only exact owned volume mountpoints.
# The root reads only public projections and secret-file metadata, then drops to
# the worker UID for the release files and immutable read-only SQLite reads.
VOLUME_PROBE = r'''
import hashlib, json, os, pathlib, sqlite3, stat, sys
from contextlib import closing
P = pathlib.Path('/qa')
roles = ('boot','pair','signed','control','state')
assert {p.name for p in P.iterdir()} == set(roles)
assert all(os.statvfs(P/r).f_flag & os.ST_RDONLY for r in roles)
def meta(p):
    s = p.lstat()
    assert (stat.S_ISDIR(s.st_mode) or stat.S_ISREG(s.st_mode) or stat.S_ISSOCK(s.st_mode)) and not p.is_symlink()
    return [s.st_uid,s.st_gid,s.st_mode,s.st_ino,s.st_nlink,s.st_size,s.st_mtime_ns]
def read(p):
    s=p.lstat(); assert stat.S_ISREG(s.st_mode) and s.st_nlink==1 and 0<=s.st_size<=256000
    return p.read_bytes()
def obj(p): return json.loads(read(p))
def fp(p): return hashlib.sha256(read(p)).hexdigest()
def listing(p): return {f.name:meta(f) for f in sorted(p.iterdir())}
def sql(p,q):
    with closing(sqlite3.connect(p.as_uri()+'?mode=ro&immutable=1',uri=True)) as c:
        c.execute('PRAGMA query_only=ON'); return c.execute(q).fetchall()
boot_file=P/'boot/boot.json'; boot_raw=read(boot_file); b=json.loads(boot_raw)
keep = ('target','revision','digest','public','computer','room')
boot = {k:b[k] for k in keep}; boot['credential_present'] = type(b.get('device_token')) is str and len(b['device_token']) == 43
assert set(b) == set(keep)|{'device_token','im_base','model_base'}
del b
j = obj(P/'control/lifecycle.json'); used = obj(P/'control/consumed.json'); done = obj(P/'pair/done.json')
assert set(used) == {'container_id','generation'}
assert set(done) == {'receipt','boot_sha256'}
assert done['boot_sha256']==j['boot_pin']==hashlib.sha256(boot_raw).hexdigest()
del boot_raw
out = dict(boot=boot, pair=done['receipt'],
           journal={k:j[k] for k in ('binding','phase','generation','relay_at','container_id','started_at','old_id')}, used=used,
           leaves={r:listing(P/r) for r in roles},
           public_hashes={r:{n:fp(P/r/n) for n in names} for r,names in
                          [('pair',('approval.json','attempt.json')),('control',('lifecycle.json','consumed.json'))]})
os.setgroups([]); os.setgid(65534); os.setuid(65534); assert os.geteuid()==65534
slot_key,pin=sys.argv[1:]; base=P/'signed/profiles'; slot=base/slot_key; release=slot/pin
assert set(listing(base))=={slot_key} and set(listing(slot))=={'registration.sqlite',pin}
names={'onboarding-config.json','resources.json','release.json','signature.hex','SOUL.md','AGENT.md','MEMORY.md','rules.md'}
assert set(listing(release))==names
registration,=sql(slot/'registration.sqlite','SELECT id,reg,active FROM seat')
out['signed'] = dict(id=registration[0], registration=json.loads(registration[1]), active=registration[2],
                     registration_sha256=fp(slot/'registration.sqlite'),
                     files={n:fp(release/n) for n in sorted(names)}, metadata=listing(release))
worker=P/'state/worker'; ws=listing(worker)
assert set(ws)=={'worker.lock','progress.sqlite','online.sock'} and stat.S_ISSOCK(ws['online.sock'][2])
scope,=sql(worker/'progress.sqlite','SELECT binding FROM scope WHERE k=1')
out['workspace'] = dict(scope=json.loads(scope[0]), files=ws,
                        claims=sql(worker/'progress.sqlite','SELECT id FROM claims ORDER BY id'),
                        anchor=sql(worker/'progress.sqlite','SELECT id,seq FROM anchor WHERE k=1'))
print(json.dumps(out))
'''


def volume_facts(d, binding, relay_image, step):
    names = {r: d.product_names[r] for r in ('signed','state','control')}
    names.update(boot=binding['boot_volume'], pair=binding['pair_volume'])
    fields = ('Name','Driver','Scope','Options','Labels','CreatedAt','Mountpoint')
    fmt = '[' + ','.join('{{json .'+f+'}}' for f in fields) + ']'
    facts, mounts = {}, []
    for role, name in names.items():
        d.check_volume(name)
        v = dict(zip(fields, json.loads(d.raw('volume','inspect','--format',fmt,name)), strict=True))
        need(v['Name']==name and v['Driver']==v['Scope']=='local' and not v['Options'] and v['CreatedAt'], 'VOLUME_DRIVER_SCOPE')
        users = d.raw('container','ls','-aq','--no-trunc','--filter','volume='+name).decode().split()
        facts[role] = dict(volume=v, users=sorted(users))
        mounts.extend(d.mount(name,'/qa/'+role,True))
    slot = sha(canon([binding['tenant'],binding['employee']]).encode())
    reader = d.create('observe-'+step, relay_image, ['--user','0:0','--cap-add','SETUID','--cap-add','SETGID',
        '--no-healthcheck','--log-driver','none',*mounts,'--entrypoint','/usr/bin/python3'],
        ['-IB','-c',VOLUME_PROBE,slot,binding['digest']])
    try:
        payload = json.loads(d.raw('start','-a',reader,timeout=20))
        need(d.raw('wait',reader,timeout=8).strip()==b'0','VOLUME_OBSERVER_EXIT')
    finally:
        d.remove(reader)
    return dict(roles=facts, content=payload)


def worker_facts(d, cid):
    w = d.check_container(cid)
    need(w and w['running'] and w['exit_code']==0, 'WORKER_NOT_RUNNING')
    fmt = '[{{json .Config.Cmd}},{{json .RestartCount}},{{json .State.Paused}},{{json .State.Restarting}}]'
    cmd, restarts, paused, restarting = json.loads(d.raw('container','inspect','--format',fmt,cid))
    need(len(cmd)==2 and cmd[0]=='launch' and HEX32(cmd[1]) and restarts==0 and paused is False and restarting is False,
         'WORKER_GENERATION_INVALID')
    mounts = {m['Destination']:[m['Name'],m['RW']] for m in w['mounts']}
    need(len(mounts)==len(w['mounts'])==4 and all(m['Type']=='volume' and m['Driver']=='local' for m in w['mounts']), 'WORKER_NOT_NAMED_VOLUMES')
    decl=json.loads(d.raw('container','inspect','--format','{{json .HostConfig.Mounts}}',cid))
    return dict(name=w['name'],declared_mounts=decl,id=cid,image=w['image'],network=w['network'],started_at=w['started_at'],generation=cmd[1],mounts=mounts,
                restarts=restarts,running=w['running'])


def im_equal(before, after):
    def stable(record):
        return {k:v for k,v in record.items() if k not in ('db_now','devices')} | {
            'devices':[{k:v for k,v in x.items() if k!='last_seen_at'} for x in record['devices']]}
    need(stable(before)==stable(after), 'IM_PLACEMENT_OR_COUNTS_CHANGED')
    need(len(before['devices'])==len(after['devices'])==1 and
         after['devices'][0]['last_seen_at']>=before['devices'][0]['last_seen_at'], 'IM_HEARTBEAT_WENT_BACKWARDS')


def unchanged(before, after):
    for k in ('server','worker','relay','volumes','model'):
        need(before[k]==after[k], k.upper()+'_CHANGED')
    im_equal(before['im'],after['im'])
    prefix=before['wire']; tail=after['wire'][len(prefix):]
    need(after['wire'][:len(prefix)]==prefix and all(event==['/api/computers/heartbeat',200] for event in tail),
         'UNEXPECTED_NATIVE_WRITE')
    need(after['server']['counts']['departures']==0,'DEPARTURE_RESERVATION_CREATED')


def exact_snapshot(expected, actual):
    need(type(actual) is dict and actual==expected and type(actual.get('deployment')) is dict and
         type(actual['deployment'].get('revision')) is int, 'PUBLIC_SNAPSHOT_SHAPE_OR_VALUE')

def resource_manifest_digest(pre,b,installed):
    return sha(resource_manifest_bytes(pre,b,installed))


def resource_manifest_bytes(pre,b,installed):
    """Rebuild the versioned inventory from independent worker, volume and release observations."""
    w, relay = pre['worker'], pre['relay']; content=pre['volumes']['content']
    roles=('boot','pair','signed','control','state'); need(set(pre['volumes']['roles'])==set(roles),'ORACLE_ROLES')
    prefix='com.weyai.de.'; volumes={}; mounts={}; declarations={m['Target']:m for m in w['declared_mounts']}
    own_fields=('tenant','employee','instance','role','workspace','host','engine_id','image_id','relay_id','revision','digest')
    for role in roles:
        v=pre['volumes']['roles'][role]['volume']; owner={prefix+k:v['Labels'][prefix+k] for k in own_fields if prefix+k in v['Labels']}
        need(owner.get(prefix+'role')==role and owner.get(prefix+'employee')==b['employee'] and owner.get(prefix+'instance')==b['instance'],'ORACLE_VOLUME_OWNER')
        volumes[role]=dict(name=v['Name'],driver=v['Driver'],scope=v['Scope'],source=v['Mountpoint'],created_at=v['CreatedAt'],owner=owner)
        if role!='pair':
            path='/boot-data' if role=='boot' else '/'+role; name,rw=w['mounts'][path]; m=declarations[path]
            need(v['Name']==name==m['Source'] and m.get('ReadOnly',False) is (not rw) and m['VolumeOptions'].get('NoCopy') is True,'ORACLE_MOUNT')
            mounts[role]=dict(destination=path,readonly=not rw,nocopy=True)
    boot=content['boot']; deployed=content['signed']['files'];public_files={n:deployed[n] for n in installed['files']}
    seat=dict(pair_owner=content['pair']['owner'],boot={k:boot[k] for k in ('public','computer','room')},release_sha256=deployed['release.json'],files=public_files)
    worker={k:w[k] for k in ('id','name','image','started_at','generation')};worker['mounts']=mounts
    envelope=dict(format='de-docker-departure-resources/1',target=boot['target'],revision=boot['revision'],digest=boot['digest'],context=b['context'],engine_id=b['engine_id'],worker=worker,relay={k:relay[k] for k in ('id','started_at')},volumes=volumes,seat=seat)
    return canon(envelope).encode()
