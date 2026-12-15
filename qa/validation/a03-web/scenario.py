"""One real Cumora room + protected base and individually approved read-only weekly capability."""
import base64,csv,datetime,hashlib,json,os,re,select,sqlite3,subprocess as sp,sys,traceback,zipfile
from contextlib import contextmanager
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];A02=HERE.parent/'a02-web';sys.path[:0]=[str(HERE),str(A02),str(ROOT/'de-server/release'),str(ROOT/'de-client/distribution')]
import worker as w,model
phase='scope';report={}
def mark(s):
    global phase
    phase=s;print('@phase '+s,flush=True)

def oracle(folder):
    def table(n):
        with (folder/(n+'.csv')).open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))
    start=datetime.datetime.fromisoformat('2026-11-30T00:00:00+08:00');end=start+datetime.timedelta(days=7);sales=table('sales');zone={x['order']:x['region'] for x in sales};groups={z:{'sales':0,'refunds':0} for z in set(zone.values())}
    for items,key,kind in [(sales,'sold_at','sales'),(table('refunds'),'refunded_at','refunds')]:
        for r in items:
            if start<=datetime.datetime.fromisoformat(r[key])<end:groups[zone[r['order']]][kind]+=int(r['cny'])
    for a in groups.values():a['net']=a['sales']-a['refunds']
    return {'total':{k:sum(g[k] for g in groups.values()) for k in ('sales','refunds','net')},'region':groups}

@contextmanager
def running(slot,im,port,digest,dev,token):
    service=w.PKG/'opt/weyai-de/service';mounts={service:'/opt/weyai-de/service',w.STORE/'current':str(w.IMAGE),slot/'weekly':'/opt/weyai-de/weekly',slot/'data':'/de-data',slot/'deployment':'/de-deployment'}
    cmd=[*w.sandbox(),*[v for p,d in mounts.items() for v in ('--ro-bind',str(p),d)],'--',*w.DROP,'/usr/bin/python3','-IB','/opt/weyai-de/weekly/weekly_resident.py'];boot=dict(im_base=f'http://127.0.0.1:{im.port}',model_base=f'http://127.0.0.1:{port}/v1',computer=dev,device_token=token,release=digest)
    with sp.Popen(cmd,stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.DEVNULL,env=w.ENV,umask=0o022,bufsize=0) as p:
        try:
            p.stdin.write(json.dumps(boot).encode()+b'\n');p.stdin.close();ready=w.event(p,'ready',40);w.need(ready['computer']==dev,'DEVICE');yield p,ready
        finally:
            if p.poll() is None:
                p.terminate()
                try:p.wait(6)
                except sp.TimeoutExpired:p.kill();p.wait(3)

def main(mode):
    assert __debug__ and mode in ('preflight','accept');print('@namespace '+os.readlink('/proc/self/ns/mnt'),flush=True)
    cgroup=Path('/proc/self/cgroup').read_text().strip().removeprefix('0::');w.need(re.fullmatch(r'/system.slice/weyai-a03-[a-f0-9]{16}\.scope',cgroup) and Path('/sys/fs/cgroup'+cgroup,'memory.swap.max').read_text().strip()=='0','SCOPE');mark('preinstall');w.preinstall();w.verify_sandbox()
    import publish,im_web
    publish.isolated();data=ROOT/'qa/fixtures/sales-week';truth=oracle(data);w.need(truth['total']['net']==sum(v['net'] for v in truth['region'].values()),'ORACLE');report['oracle']=truth
    if mode=='preflight':return dict(status='A03_WSL_PREREQUISITES_ONLY',oracle=truth)
    from weekly_addon import issue,install
    from weekly_delivery import WeeklyDelivery,Principal
    from ledger import Refused,key
    mark('base_release');digest,body,pub=publish.deploy();owner=w.publish_snapshot(digest,body);report.update(base_release=digest,base_install=pub,archives={k:body[k] for k in ('runtime_sha256','employee_sha256')})
    mark('issue_weekly_addon');catalog=Path('/var/lib/a03-catalog');catalog.mkdir(mode=0o700);out=catalog/'issued';issue(ROOT,out,digest,body['target']);trusted=catalog/'independent.der';trusted.write_bytes((out/'root.der').read_bytes());trusted.chmod(0o400)
    slot=Path('/opt/weyai-de/weekly-seat');db=catalog/'addon.sqlite';receipts=[];report['turns']=receipts;report['provider']='scripted-loopback'
    with im_web.company() as im,model.peer() as (port,log,errors):
        mark('approve_and_install_addon');target=body['target'];dev,token=w.enrolled(im,target);ctl=WeeklyDelivery(db,w.STORE/'current',pub,trusted,out/'weekly.zip',data,slot,im.room,'2026-11-30',install)
        publisher=Principal('A','weekly-publisher','publisher');deployer=Principal('A','weekly-deployer','deployer');viewer=Principal('A','weekly-viewer','viewer');negative={}
        for label,actor,method,expected in [('before_approval',deployer,ctl.deploy,'NOT_APPROVED'),('other_org',Principal('B','other','publisher'),ctl.approve,'NOT_FOUND')]:
            try:method(actor,ctl.digest)
            except Refused as e:w.need(str(e)==expected and not slot.exists(),'AUTH_CONTROL');negative[label]=expected
            else:raise ValueError('UNAUTHORIZED')
        ctl.approve(publisher,ctl.digest);w.need(not slot.exists(),'EARLY_INSTALL');addon=ctl.deploy(deployer,ctl.digest);w.need(ctl.db.view(viewer,target['employee'])['last_receipt']==addon and ctl.deploy(deployer,ctl.digest)==addon,'ADDON_RECEIPT');report.update(addon=addon,addon_denied=negative,addon_key_sha256=w.file_sha(trusted),room=im.room,device=dev,owner=owner)
        with sqlite3.connect(db.as_uri()+'?mode=ro',uri=True) as con:report['addon_journal']=con.execute('select event,actor from journal order by id').fetchall()
        mark('installed_weekly_employee');w.need(im.rows()==[],'ROOM_NOT_EMPTY')
        with running(slot,im,port,digest,dev,token) as (proc,ready):
            report['worker_generation']=ready['worker'];prior=[];expected=[model.HELLO,model.text('total',truth['total']),model.text('region',truth['region'])]
            for i,(q,a) in enumerate(zip(model.QUESTIONS,expected)):
                mark(('greeting','weekly_total','regional_followup')[i]);w.need(im.rows()==prior,'UNEXPECTED_HISTORY')
                try:view=im.ask(q,a)
                except Exception:
                    if select.select([proc.stdout],[],[],1)[0]:w.event(proc,'posted',2)
                    raise
                finally:report.update(last_db_rows=im.rows(),model_steps=log.copy(),model_errors=errors.copy())
                posted=w.event(proc,'posted',10);turn=w.event(proc,'weekly_turn',10);rec=dict(web=view,posted=posted,worker=turn);receipts.append(rec)
                prior.extend([dict(id=view['origin'],room=im.room,author=owner,body=q,quote=None),dict(id=view['reply'],room=im.room,author=target['employee'],body=a,quote=view['origin'])]);w.need(prior==im.rows() and turn['origin']==posted['origin']==view['origin'] and turn['reply']==posted['reply']==view['reply'] and view['quoteJump'] and view['authMeId']==owner and view['chromiumSandbox'] and turn['history_pairs']==i and turn['sdk_exit']==0 and turn['session']==ctl.binding['session_id'],'TURN_CHAIN')
                want=[] if not i else [dict(id=log[-1]['id'],view=('total','region')[i-1],result_sha256=key(truth[('total','region')[i-1]]),read_files=['sales.csv','refunds.csv'])];w.need(turn['calls']==want and (not i or log[-1]['result']==truth[('total','region')[i-1]]),'NATIVE_CALL')
            with sqlite3.connect((w.STATE/'origins.sqlite').as_uri()+'?mode=ro',uri=True) as con:
                links=con.execute('select origin,reply from weekly_pair where room=? order by rowid',(im.room,)).fetchall();w.need(links==[(r['web']['origin'],r['web']['reply']) for r in receipts],'ORIGIN_LEDGER');report['committed_pairs']=len(links)
            w.need(not errors and [x['kind'] for x in log]==['greeting','call','answer','call','answer'] and log[1]['id']!=log[3]['id'],'MODEL_TRANSACTION');report.update(sql=prior,external_model_requests=0)
    # Preserve only the verified public program and public issuer identity. Never export a seat, catalog or keypair.
    with zipfile.ZipFile(out/'weekly.zip') as z:
        w.need(set(z.namelist())==set(addon['files'])|{'manifest.json','manifest.sig'} and all(hashlib.sha256(z.read(n)).hexdigest()==h for n,h in addon['files'].items()),'EXPORT_MEMBERS')
    w.need(w.file_sha(out/'weekly.zip')==addon['addon_sha256'] and trusted.stat().st_size==44,'EXPORT_PIN')
    print('@public '+json.dumps({n:base64.b64encode(p.read_bytes()).decode('ascii') for n,p in [('weekly.zip',out/'weekly.zip'),('issuer-public.der',trusted)]}),flush=True)
    return dict(status='PASS_A03_INSTALLED_WEB_WEEKLY_LOCAL',**report)

if __name__=='__main__':
    try:result=main(sys.argv[1]);print('@result '+json.dumps(result,ensure_ascii=True),flush=True)
    except Exception as e:
        tag=str(e) if re.fullmatch('[A-Z][A-Z0-9_]{0,100}',str(e)) else type(e).__name__;print('@error '+json.dumps(dict(stage=phase,code=tag,sites=[Path(f.filename).name+':'+str(f.lineno) for f in traceback.extract_tb(e.__traceback__)[-5:]],observed=report),ensure_ascii=True),flush=True);sys.exit(2)
