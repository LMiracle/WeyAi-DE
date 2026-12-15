"""Observe a single installed-candidate DM. Dry run uses no config. Live mode is restricted to the one authorized case; never retry it."""
import hashlib,json,os,queue,re,runpy,secrets,subprocess as sp,sys,threading,time
from pathlib import Path
HERE=Path(__file__).resolve().parent; ROOT=HERE.parents[2]; EV=ROOT/'qa/evidence'; IM=HERE.parent/'installed-dm'
sys.path.insert(0,str(HERE));from boundary import Gate,need,claim,oracle,project,public_answer,sample
JOIN='verify13-installed-211004c2b9c85815'; BASE=EV/'verify13-bundle-20261208T145408Z-2b6a14'; LAYER=EV/JOIN/'layer'; ENDPOINT=ROOT/'qa/spikes/server-model/live_endpoint.py'
RUNTIME='46667ef70cb0380ed8fa4354629bfc822de5bb2773ea21a40959909bfbe9fa3b'; APP='7b9a9d39a907e8924ddca82deb090b2c297abd2bfa4804e27eb10496572071bf'; KEY='c86f3831d1059d12fe1f2ac235b9bc11d442e6a22a46dee690fe97b8d659aa7a'; CLAIM=EV/'a02-installed-real-model-once/claim.json'
load=lambda p:json.loads(p.read_bytes()); sha=lambda b:hashlib.sha256(b).hexdigest()
def digest(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def gates():
    need([digest(p) for p in (BASE/'artifact/candidate.zip',LAYER/'employee.zip',LAYER/'root.der')]==[RUNTIME,APP,KEY],'ARCHIVES');need(digest(ENDPOINT)=='351448c163b5cc74fcc9650b3dbb25d8540fdfe6086237dca7249b75436d5dd5','ENDPOINT_CODE')
    files=[*HERE.glob('*.py'),*HERE.glob('*.mjs'),ENDPOINT,*[IM/i for i in ('namespace.py','human.mjs','readback.py')],*[ROOT/'qa/spikes/t03-im-bridge'/i for i in ('isolated.sh','host.ts','http.mjs','materialize.py')],*[ROOT/'de-client/distribution'/i for i in ('install.py','employee_release.py')]]
    return {p.relative_to(ROOT).as_posix():digest(p) for p in files}
def validate(out,r):
    n=r['nonce'];ev=r['events'];need([v['event'] for v in ev]==['unassigned-denied','online','observed-input','model-input','business','employee-exit','sql'],'EVENT_ORDER');no,online,obs,req,b,x,db=ev
    package=load(out/'layer-install.txt');neg=load(out/'rejections.json');v1=load(out/'verify.json')
    need(v1==load(EV/JOIN/'verify.json') and package==load(EV/JOIN/'layer-install.txt') and (package['employee_sha256'],package['runtime_sha256'],package['root_sha256'])==(APP,RUNTIME,KEY),'INSTALL_READBACK');need(neg['wrong_registration']=='BINDING' and neg['wrong_target_entries']==0 and neg['changed_employee_code']=='PAYLOAD' and neg['employee_active'] is False,'NEGATIVE_READBACK');need(not (out/'issue.txt').exists() and not (out/'layer').exists(),'UNEXPECTED_ISSUANCE')
    need(r['exit']==0 and r['markers'][-1]=='@clean_exit' and no==dict(event='unassigned-denied',exit=2,modelRequests=0),'EXIT');need(online['entrySha']==package['files']['employee.py'] and online['entry'].endswith('/ns-'+n+'/seat/app/employee.py') and online['kind']=='agent' and db['assignment']==[dict(tenant='A',employee='A-sales',host='A-test-linux',computer=online['computer'])],'IDENTITY');need((online['tenant'],online['employee'])==('A','A-sales'),'IDENTITY');need(b['hist']==db['rows'] and len(db['rows'])==2 and db['runs']==db['llm']==0 and b['otherHistory']==404 and b['peer']=='metered-host-pipe','HISTORY');u,v=db['rows'];engine=b['posted']['engine'];same=sha(v['body'].encode());need(req['text']==u['body']==sample(n) and u['quote'] is None and u['author']=='A-requester' and obs['origin']==u['id']==v['quote'] and v['id']!=u['id'] and obs['room']==v['room']==u['room'] and b['posted']['reply']==v['id'] and v['author']=='A-sales','CORRELATION');need(v['body']==oracle(n) and b['posted']['body_sha256']==r['model']['public_sha256']==same and b['requestSha']==req['requestSha'] and b['modelRequests']==x['modelRequests']==1 and x['exit']==0 and engine['finish']=='completed' and engine['sdk_exit']==0 and engine['cli_version']=='0.2.3-alpha.3','ENGINE_RESULT');need(r['external_attempts']==(1 if r['mode']=='live' else 0),'COUNT')
    if r['mode']=='live':need(r['model']['http']==200 and load(CLAIM)['nonce']==n and load(CLAIM)['body_sha256']==r['model']['projection_sha256'],'HTTP_AND_BUDGET')
def run(mode,qualified):
    inputs=gates();live=mode=='live'
    if live:
        need(re.fullmatch(r'verify13-installed-[0-9a-f]{16}',qualified) and not CLAIM.exists(),'BUDGET_OR_PREFLIGHT');dry=load(EV/qualified/'model-receipt.json');validate(EV/qualified,dry);need(dry['mode']=='dry' and dry['result']=='PASS_OFFLINE' and dry['inputs']==inputs,'DRY_INPUTS')
    n=secrets.token_hex(8);out=EV/('verify13-installed-'+n);out.mkdir();mnt=IM/('ns-'+n);mnt.mkdir();print(out.relative_to(ROOT),flush=True);env={k:os.environ[k] for k in ('SystemRoot','WINDIR')};wsl=[str(Path(env['SystemRoot'])/'System32/wsl.exe'),'-d','Ubuntu-22.04','--exec','/usr/bin/env','-i','LANG=C.UTF-8','PATH=/usr/sbin:/usr/bin:/bin'];r=dict(nonce=n,mode=mode,preflight=qualified,result='FAIL',inputs=inputs,events=[],markers=[],external_attempts=0);p=None
    try:
        uts=sp.check_output(wsl+['readlink','/proc/self/ns/uts'],cwd=ROOT,env=env,text=True,timeout=15).strip();need(re.fullmatch(r'uts:\[\d+\]',uts),'UTS');end=time.monotonic()+300
        p=sp.Popen(wsl+['timeout','-k','4','260','unshare','--mount','--propagation','private','--uts','--net','--ipc','--pid','--fork','--kill-child','--mount-proc','/usr/bin/python3','-I','-B','qa/validation/installed-dm/namespace.py',n,'metered',uts,JOIN],cwd=ROOT,env=env,stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.DEVNULL,bufsize=0);q=queue.Queue()
        def pump():
            for line in p.stdout:q.put(line)
            q.put(None)
        threading.Thread(target=pump,daemon=True).start()
        while True:
            line=q.get(timeout=max(.1,end-time.monotonic()));need(time.monotonic()<end,'DEADLINE')
            if line is None:break
            need(len(line)<16384,'OUTPUT_BOUND');s=line.decode('utf8').strip()
            if re.fullmatch(r'@[a-z_]+|cache_blobs=\d+ npm=\d+ deb=\d+',s):r['markers'].append(s);continue
            need(s.startswith('{'),'OBS_PROTOCOL');e=json.loads(s);kind=e['event'];need(kind in ('unassigned-denied','online','observed-input','model-input','business','employee-exit','sql','failure','peer_reject'),'EVENT_TYPE');r['events'].append(e)
            if kind!='model-input':continue
            need([v['event'] for v in r['events']]==['unassigned-denied','online','observed-input','model-input'] and '@installed' in r['markers'],'PRE_DISPATCH');neg=load(out/'rejections.json');need(neg['employee_active'] is False and neg['wrong_target_entries']==0,'NEGATIVE_PREFLIGHT');no,online,obs,_=r['events'];need(no['exit']==2 and no['modelRequests']==0 and online['employee']=='A-sales' and online['tenant']=='A' and online['entrySha']==load(out/'layer-install.txt')['files']['employee.py'] and obs['author']=='A-requester' and obs['body_sha256']==sha(sample(n).encode()),'PRE_DISPATCH_IDENTITY')
            body=project(e,n);bh=sha(json.dumps(body,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode());r['model']=dict(projection_sha256=bh,transport='one HTTPS POST' if live else 'host offline rehearsal',provider_stream=False)
            if live:
                ep=runpy.run_path(str(ENDPOINT));cfg=ep['config']();CLAIM.parent.mkdir(exist_ok=True);claim(CLAIM,n,bh);r['external_attempts']=1
                try:status,media,raw=ep['send'](cfg,body)
                except ep['ProbeError'] as ex:raise Gate(str(ex)) from None
                r['model']['http']=status;ans=public_answer(media,raw);del raw,cfg
            else:ans=oracle(n)
            r['model']['public_sha256']=sha(ans.encode());need(ans==oracle(n),'AMOUNT_MISMATCH');p.stdin.write((json.dumps(dict(requestSha=e['requestSha'],answer=ans))+'\n').encode('ascii'));p.stdin.close()
        r['exit']=p.wait(timeout=10);validate(out,r);need(gates()==inputs,'CHANGED_INPUTS');r['result']='PASS_INSTALLED_LIVE_DM' if live else 'PASS_OFFLINE'
    except Exception as ex:
        r['error']=str(ex) if isinstance(ex,Gate) and re.fullmatch('[A-Za-z0-9_]{1,80}',str(ex)) else type(ex).__name__
    finally:
        if p is not None:
            if not p.stdin.closed:p.stdin.close()
            if p.poll() is None:
                try:p.wait(timeout=80)
                except sp.TimeoutExpired:p.kill();p.wait(timeout=10)
            p.stdout.close();r['exit']=p.returncode
        mnt.rmdir();(out/'model-receipt.json').write_text(json.dumps(r,ensure_ascii=False,indent=2),encoding='utf8');print(r['result'],r.get('error',''),r['markers'],[e['event'] for e in r['events']], 'external_attempts',r['external_attempts'],flush=True)
    return int(r['result']=='FAIL')
if __name__=='__main__':
    need(__debug__ and sys.platform=='win32','HOST');args=sys.argv[1:];need(args==['dry'] or len(args)==2 and args[0]=='live','USAGE');sys.exit(run(args[0],args[1] if len(args)>1 else None))
