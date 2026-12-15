"""Fresh containers on one local named pipe only. Never inherit image entrypoint or mount parent trees."""
import datetime, json, pathlib, re, secrets, subprocess, tempfile

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRODUCT = ROOT / 'de-client/distribution'
DB = ROOT / 'qa/evidence/t05-web-20261208-004831/attempt1/web.sqlite'
DC = ['docker','--context','desktop-linux']
IMAGE = 'sha256:6c55ddbef96911f9f36d1330ffe3f7557c019d49434e738cafabd1a3dd6b4bac'

def call(args, timeout=60):
    return subprocess.run(args, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=timeout)

def checked(args):
    p = call(args)
    if p.returncode: raise RuntimeError((args, p.stderr))
    return p.stdout.strip()

def new_run():
    d = ROOT/'qa/evidence'/('verify13-bundle-'+datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+secrets.token_hex(3))
    d.mkdir(); return d

def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n', encoding='utf8')

def sandbox(out, stage, mounts, cmd, hostname='A-test-linux'):
    endpoint = checked(DC+['context','inspect','desktop-linux','--format','{{.Endpoints.docker.Host}}'])
    if endpoint != 'npipe:////./pipe/dockerDesktopLinuxEngine': raise RuntimeError('LOCAL_ONLY')
    name = out.name+'-'+stage+'-'+secrets.token_hex(2)
    args = DC+['create','--name',name,'--label','de.bundle='+name,'--hostname',hostname,'--pull=never','--network','none','--read-only','--user','65534:65534','--cap-drop','ALL','--security-opt','no-new-privileges','--memory','1g','--cpus','2','--pids-limit','96','--tmpfs','/tmp:rw,nosuid,nodev,noexec,mode=1777,size=256m','--tmpfs','/var/lib/mysql:rw,nosuid,nodev,noexec,size=1m']
    for source, dest, writable in mounts:
        p = source.resolve(strict=True)
        if writable and out.resolve() not in p.parents: raise ValueError('WRITE_SCOPE')
        args += ['--mount','type=bind,src='+p.as_posix()+',dst='+dest+('' if writable else ',readonly')]
    args += ['--entrypoint','/usr/bin/python3',IMAGE,'-I','-B',*cmd]
    cid = checked(args)
    if not re.fullmatch('[0-9a-f]{64}',cid): raise RuntimeError('CONTAINER_ID')
    record = dict(container=cid,command=args,endpoint=endpoint,image=IMAGE)
    try:
        inspected=json.loads(checked(DC+['inspect','--format','{{json .HostConfig}}',cid])); actual=json.loads(checked(DC+['inspect','--format','{{json .Mounts}}',cid]))
        user=checked(DC+['inspect','--format','{{.Config.User}}',cid]); host=checked(DC+['inspect','--format','{{.Config.Hostname}}',cid])
        expected={(dst,w) for _,dst,w in mounts}; bound={(m['Destination'],m['RW']) for m in actual if m['Type']=='bind'}
        assert expected==bound and all(m['Type'] in ('tmpfs','bind') for m in actual) and user=='65534:65534' and host==hostname
        assert inspected['NetworkMode']=='none' and inspected['ReadonlyRootfs'] and inspected['CapDrop']==['ALL'] and 'no-new-privileges' in inspected['SecurityOpt'] and not inspected['Privileged'] and 'noexec' in inspected['Tmpfs']['/tmp']
        record['isolation']=dict(network='none',user=user,root_readonly=True,cap_drop=inspected['CapDrop'],no_new_privileges=True,mounts=sorted(bound),tmpfs=inspected['Tmpfs'],hostname=host)
        start=DC+['start','-a',cid]; record['start']=start
        r=call(start,180); (out/(stage+'.stdout')).write_text(r.stdout,encoding='utf8'); (out/(stage+'.stderr')).write_text(r.stderr,encoding='utf8')
        rc=int(checked(DC+['inspect','--format','{{.State.ExitCode}}',cid])); record.update(container_exit=rc,cli_exit=r.returncode)
        if rc!=r.returncode: raise RuntimeError('CLI_EXIT_DISAGREES')
        return rc
    finally:
        if checked(DC+['inspect','--format','{{index .Config.Labels "de.bundle"}}',cid])!=name: raise RuntimeError('SCOPE_MISMATCH')
        checked(DC+['rm','-f','-v',cid]); missing=call(DC+['container','inspect',cid]); record['removed']=missing.returncode!=0 and 'No such' in missing.stderr
        dump(out/(stage+'.container.json'),record)
        if not record['removed']: raise RuntimeError('REMOVE_UNCONFIRMED')
