"""Trusted local deployer CLI for an already provisioned release API. No host provisioning."""
from contextlib import closing
import http.client,json,re,sys

def request(args):
    if not 1<=args.port<=65535 or not re.fullmatch(r'[A-Za-z0-9_-]{1,80}',args.employee):raise ValueError('INVALID_TARGET')
    op='approve' if args.approve is not None else 'deploy' if args.run is not None else 'reconcile' if getattr(args,'reconcile',None) is not None else None
    digest=args.approve if op=='approve' else args.reconcile if op=='reconcile' else args.run
    if op and not re.fullmatch('[0-9a-f]{64}',digest):raise ValueError('INVALID_DIGEST')
    raw=sys.stdin.buffer.read(2049)
    if not 0<len(raw)<=2048:raise ValueError('PRIVATE_CREDENTIAL_REQUIRED')
    token=raw.removesuffix(b'\n').removesuffix(b'\r').decode('ascii')
    if not re.fullmatch('[A-Za-z0-9._~-]{16,2048}',token):raise ValueError('PRIVATE_CREDENTIAL_REQUIRED')
    upgrade=getattr(args,'cmd',None)=='employee-upgrade';path='/v1/employees/'+args.employee+'/release/'+('employee-upgrade' if upgrade else 'offline-trial');headers={'Authorization':'Bearer '+token,'Cache-Control':'no-store'};body=None
    if op:path+='/'+op;headers['Content-Type']='application/json';body=json.dumps({'digest':digest}).encode()
    with closing(http.client.HTTPConnection('127.0.0.1',args.port,timeout=180)) as c:
        c.request('POST' if op else 'GET',path,body=body,headers=headers)
        with c.getresponse() as r:
            data=r.read(8193)
            if len(data)>8192 or r.getheader('Content-Type','').split(';')[0]!='application/json':raise ValueError('TRIAL_UNCONFIRMED')
            v=json.loads(data)
            if r.status!=200:
                tag=v.get('error');raise ValueError(tag if isinstance(tag,str) and re.fullmatch('[A-Z_]{1,64}',tag) else 'TRIAL_UNCONFIRMED')
            if v.get('target',{}).get('employee')!=args.employee or (op and v.get('digest')!=digest):raise ValueError('TRIAL_UNCONFIRMED')
            if upgrade:
                if v.get('format')!='de-employee-package-upgrade/1' or v.get('phase') not in ('preview','approved','stop_reserved','install_reserved','start_reserved','verified'):raise ValueError('UPGRADE_UNCONFIRMED')
            elif v.get('activation_allowed') is not False or v.get('format')!='de-release-offline-trial/1' or v.get('im_online','absent') is not None:raise ValueError('TRIAL_UNCONFIRMED')
            return v

def execute(args):
    try:print(json.dumps(request(args),ensure_ascii=True,sort_keys=True))
    except (OSError,http.client.HTTPException,ValueError,KeyError,TypeError,AttributeError) as e:
        code=str(e);print(json.dumps({'error':code if re.fullmatch('[A-Z_]{1,64}',code) else 'TRIAL_UNCONFIRMED'}));raise SystemExit(2)
