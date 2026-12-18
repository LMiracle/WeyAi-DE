"""Isolated single-host packaging rehearsal; no production OAuth registration."""
import argparse,hashlib,hmac,json,os,secrets,subprocess as sp,urllib.request as http,urllib.error
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
PROJECT='weyai20rc'
PRIVATE=ROOT/'.de16'/PROJECT
IMAGES=dict(im='weyai-de16-im:work20',server='weyai-de16-server:rc20',member='weyai-de16-member:rc20',worker1='weyai-de16-worker:rc20',worker2='weyai-de16-worker:rc20')

def docker(*args,env=None,data=None):
    result=sp.run(['docker',*args],input=data,cwd=ROOT,env=env,capture_output=True,text=True,timeout=210)
    if result.returncode:
        # Compose may include interpolated values in error logs. Do not echo the input.
        raise RuntimeError('docker '+args[0]+' failed: '+str(result.returncode))
    return result.stdout.strip()

def bundle(*,project=PROJECT,private=PRIVATE,images=IMAGES,port=18771,initialize=True):
    if docker('context','show')!='desktop-linux':raise SystemExit('Unexpected Docker context')
    pins={role:docker('image','inspect','-f','{{.Id}}',name) for role,name in images.items()}
    vault=private/'private.json';wrap=private/'slot.key'
    if not vault.exists() or not wrap.exists():
        if not initialize or private.exists() or docker('volume','ls','-q','--filter','name='+project) or docker('ps','-aq','--filter','label=com.docker.compose.project='+project):
            raise SystemExit('Existing state: restore original credentials, do not regenerate')
        private.mkdir(parents=True,mode=0o700)
        with vault.open('x') as stream:json.dump({k:secrets.token_hex(32) for k in ('DE_BOOTSTRAP_TOKEN','DE_INTERNAL_TOKEN')},stream)
        with wrap.open('xb') as stream:stream.write(secrets.token_bytes(32))
    if wrap.stat().st_size!=32:raise SystemExit('Invalid slot key')
    credentials=json.loads(vault.read_bytes())
    if set(credentials)!={'DE_BOOTSTRAP_TOKEN','DE_INTERNAL_TOKEN'}:raise SystemExit('Invalid vault')
    env=dict(os.environ,**credentials,COMPOSE_DISABLE_ENV_FILE='1',DE_SERVER_PORT=str(port),DE_MEMBER_PORT=str(port+1),DE_MODEL_URL='http://host.docker.internal:18773',DE_LOCAL_MODELS='qwen2.5:1.5b,qwen3:4b')
    key=hmac.new(wrap.read_bytes(),b'de-im-member-v1',hashlib.sha256).hexdigest()
    services={k:dict(image=v) for k,v in pins.items()}
    for role in ('im','member'):services[role]['environment']=dict(DE_IM_SIGNING_KEY=key)
    services['member']['environment'].update(DE_IM_NATIVE_ORIGIN='http://127.0.0.1:'+str(port+1),DE_IM_CALLBACK_MODE='unregistered')
    for role in ('server','worker1','worker2'):services[role]['secrets']=['de_slot_wrap']
    overlay=json.dumps(dict(services=services,secrets=dict(de_slot_wrap=dict(file=str(wrap)))))
    def compose(*args):
        return docker('compose','--env-file',os.devnull,'-p',project,'-f','deploy/enterprise16/compose.yaml','-f','deploy/enterprise16/dsh16.yaml','-f','-',*args,env=env,data=overlay)
    return pins,compose

def verify(pins,compose,*,project=PROJECT,port=18771):
    member_port=port+1
    for role,pin in pins.items():
        cid=compose('ps','-q',role)
        if not cid:raise RuntimeError(role+' missing')
        data=docker('inspect','-f','{{.Image}} {{.State.Health.Status}} {{range .Mounts}}{{.Name}} {{end}}',cid).split()
        if data[:2]!=[pin,'healthy'] or (role!='member' and project+'_'+role not in data):raise RuntimeError(role+' drift')
        print(role,pin[7:19],'healthy')
    for port,token in [(port,b'setBaseUrl'),(member_port,b'/assets/')]:
        with http.urlopen(f'http://127.0.0.1:{port}/',timeout=6) as res:
            if token not in res.read():raise RuntimeError('page mismatch')
    for path,data,code in [('api/auth/me',None,401),('sso/start',b'{"client":"desktop"}',409),('sso/start',b'{"client":"web"}',409)]:
        req=http.Request(f'http://127.0.0.1:{member_port}/'+path,data,{'Content-Type':'application/json'})
        try:http.urlopen(req,timeout=6)
        except urllib.error.HTTPError as exc:
            if exc.code!=code:raise
        else:raise RuntimeError('unexpected authorization')
    print('PASS isolated pages, member denial and callback fence')

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['up','verify','stop','upgrade']);args=p.parse_args()
    pins,compose=bundle()
    if args.action=='stop':
        for roles in [('server','member'),('worker1','worker2'),('im',)]:
            compose('stop','-t','45',*roles)
            for role in roles:
                cid=compose('ps','-a','-q',role)
                state=docker('inspect','-f','{{.State.Status}} {{.State.ExitCode}} {{.State.OOMKilled}}',cid)
                print(role,state)
                if state!='exited 0 false':raise SystemExit('unclean shutdown: '+role)
    else:
        if args.action=='upgrade' and compose('ps','-q'):raise SystemExit('Stop isolated project first')
        if args.action in ('up','upgrade'):
            compose('up',*(['--no-recreate'] if args.action=='up' else []),'-d','--wait','--wait-timeout','155','--pull','never')
        verify(pins,compose)
