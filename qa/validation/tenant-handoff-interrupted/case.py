from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import closing
import hashlib,importlib.util,json,os,re,select,shutil,sqlite3,subprocess as sp,sys,time,traceback
HERE=Path(__file__).resolve().parent;QA=HERE.parent;ROOT=HERE.parents[2];spec=importlib.util.spec_from_file_location('handoff_fixture',QA/'tenant-handoff-intent/case.py');base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base);rt=base.rt;old=base.old;need=rt.need;L=base.L
sys.path.insert(0,str(ROOT/'de-server/tenant'));from employees import Employees

def main(mode,nonce):
    need(mode=='accept' and re.fullmatch('[0-9a-f]{16}',nonce) and Path('/proc/self/cgroup').read_text().strip()=='0::/system.slice/weyai-tenant-runtime-'+nonce+'.scope','SCOPE');print('@namespace '+os.readlink('/proc/self/ns/mnt'),flush=True);rt.g_im._a02_helpers()._isolated();rt.mark('isolated_console');
    with TemporaryDirectory(dir='/tmp',prefix='handoff-panel-') as home:
        root=Path(home);keys=root/'keys';keys.mkdir();sp.run(['/usr/bin/openssl','genpkey','-algorithm','Ed25519','-out',str(keys/'lease.pem')],capture_output=True,check=True);pub=sp.check_output(['/usr/bin/openssl','pkey','-in',str(keys/'lease.pem'),'-pubout','-outform','DER'])[-32:].hex();base.setup(pub);original=rt.g_im._prepare
        def prepare(helper,folder):
            original(helper,folder);p=folder/'resident.sh';t=p.read_text();a='stage=postgres\n';need(t.count(a)==1,'PATCH');p.write_text(t.replace(a,'(cd "$M/test"; git apply --check "$project/de-im/patches/employee-handoff-preview.patch"; git apply "$project/de-im/patches/employee-handoff-preview.patch")\n'+a));p=folder/'host.fixture';t=p.read_text();a="if(req.path==='/api/de-handoffs'";need(t.count(a)==1,'METER');p.write_text(t.replace(a,"if(req.path.startsWith('/api/de-handoff-placement/')&&req.method==='GET')kind='placement_get';else "+a))
        rt.g_im._prepare=prepare;reg=root/'registry';L.init(reg);ctl=root/'ui.sqlite';actor='local-operator';org=old.TENANT;emp=old.SALE;s=Employees(ctl);s.provision(org,'隔离企业','A',actor);s.resource(org,'owner','contact','负责人');s.resource(org,'host','host-old','原主机');s.resource(org,'host','host-new','目标主机');s.save(actor,org,emp,0,dict(name='销售',owner='contact',host='host-old',groups=[],skills=[],plugins=[],soul='',agent='',memory='',rules=''))
        with rt.g_im.company() as im:
            from http.client import HTTPConnection,RemoteDisconnected
            from urllib.parse import urlsplit
            a,_=old.pair(im,'src-'+nonce);b,_=old.pair(im,'dst-'+nonce);before=old.read_db(im);wire=im._directory/'home/intent-wire';finance=old.PEER;s.save(actor,org,finance,0,dict(name='财务',owner='contact',host='host-old',groups=[],skills=[],plugins=[],soul='',agent='',memory='',rules=''));roster={emp:'prepare',finance:'dispatch'};records=[]
            frames={};leases=[]
            for employee in roster:
                A=dict(tenant=org,employee=employee,im=employee,host='host-old',instance=a);D=A|dict(host='host-new',instance=b);leases.append(L.control('issue',reg,keys,700,A)['body']);frames[employee]=dict(registry=str(reg),keys=str(keys),workspace='A',source=A,destination=D,im_port=im.port,owner_session=im.owner)
            for f in [root,keys,keys/'lease.pem',reg,reg/'anchor.sqlite',ctl]:os.chown(f,61122,65534)
            root.chmod(0o700);env=im._helper.CLEAN_ENV;time.sleep(max(0,(max(l['expires_ms'] for l in leases)-time.time_ns()//1000000+35)/1000));
            def launch(frame,cut=None):
                r,w=os.pipe();rc,wc=os.pipe();os.write(w,json.dumps(frame).encode());os.close(w);python=['/usr/bin/python3','-IB'];exe=(python+[str(HERE/'cut.py'),cut,str(wc)]) if cut else (python+[str(ROOT/'de-server/tenant/manage.py')]);cmd=['setpriv','--reuid=61122','--regid=65534','--clear-groups','--no-new-privs',*exe,'--db',str(ctl),'serve','--port','0','--session-pipe','--handoff-fd',str(r)];
                try:proc=sp.Popen(cmd,pass_fds=(r,wc) if cut else (r,),stdin=sp.DEVNULL,stdout=sp.PIPE,stderr=sp.DEVNULL,bufsize=0,env=env)
                finally:os.close(r);os.close(wc)
                try:
                    need(select.select([proc.stdout],[],[],12)[0],'SERVER_TIMEOUT');entry=json.loads(proc.stdout.readline(4096));need(set(entry)=={'origin','grant'},'SESSION');return proc,entry,rc
                except BaseException:
                    if proc.poll() is None:proc.terminate();proc.wait(6)
                    os.close(rc);raise
            def http(entry,path,data=None,cookie=None):
                u=urlsplit(entry['origin']);headers={'Origin':entry['origin'].rstrip('/'),'Content-Type':'application/json'}
                if cookie:headers['Cookie']=cookie
                with closing(HTTPConnection('127.0.0.1',u.port,timeout=9)) as con:
                    con.request('POST' if data is not None else 'GET',path,body=json.dumps(data).encode() if data is not None else None,headers=headers);res=con.getresponse();raw=res.read(16385);need(len(raw)<=16384 and res.status==200,'HTTP_'+str(res.status));return json.loads(raw),res.getheader('Set-Cookie')
            def query(path,sql,params=()):
                with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as c:return [list(x) for x in c.execute(sql,params)]
            def snap(op,employee):
                local=query(ctl,'SELECT id,state,actor,approval FROM console_moves WHERE id=? AND emp=?',(op,employee));need(len(local)==1,'LOCAL_ROW');g=json.loads(local[0][3]);signed=query(reg/'anchor.sqlite','SELECT state,approval,envelope,new_assignment FROM handoff_intents WHERE id=?',(op,));grant=query(reg/'anchor.sqlite','SELECT gen,target,expiry FROM authority WHERE tenant=? AND employee=?',(org,employee))[0];anchor=query(reg/'anchor.sqlite','SELECT approval_sha,original_authority_sha,issued_sha FROM handoff_claim_anchor WHERE id=?',(op,))[0];need(anchor[0]==L.sha(L.json_bytes(g)),'APPROVAL_SHA');issued=None
                if signed:
                    state,packed,envelope,new=signed[0];need(packed==L.json_bytes(g) and anchor[2]==L.sha(envelope),'SIGNED_SHA');e=json.loads(envelope);body=L.verified(e['lease'],pub,L.lease);L.ed25519(e['body'],public=pub,signature=e['signature']);need(body['target']==g['destination'] and e['body']['id']==op and e['body']['source_assignment']==g['source_assignment'],'SIGNED_INPUT');issued=dict(state=state,generation=body['generation'],target=body['target'],new_assignment=new,envelope_sha=anchor[2])
                return dict(local=local[0][:3],anchor=anchor,authority=dict(generation=grant[0],target=json.loads(grant[1]),expiry=grant[2]),signed=issued,registry_sha=hashlib.sha256((reg/'anchor.sqlite').read_bytes()).hexdigest(),placement=old.read_db(im),im_receipts=im._query("SELECT count(*) FROM de_handoff_receipt WHERE workspace='A'"),wire=wire.read_text().splitlines() if wire.exists() else [])
            for employee,where in roster.items():
                frame=frames[employee];phase='before_issue' if where=='prepare' else 'before_dispatch';rt.mark(phase);api=f'/api/tenants/{org}/employees/{employee}/handoff';proc,entry,rc=launch(frame,where)
                try:
                    _,cookie=http(entry,'/api/session',{'grant':entry['grant']});cookie=cookie.split(';')[0];preview,_=http(entry,api+'/preview',{'host':'host-new'},cookie);op=preview['id']
                    try:http(entry,api+'/confirm',{'id':op},cookie)
                    except (RemoteDisconnected,ConnectionResetError):pass
                    else:raise ValueError('ACK_UNEXPECTED')
                    need(proc.wait(5)==-9 and json.loads(os.read(rc,4096))==dict(id=op,at=where),'WRONG_CUT')
                finally:
                    os.close(rc)
                    if proc.poll() is None:proc.terminate();proc.wait(6)
                before_check=snap(op,employee);need(before_check['local']==[op,'claiming',actor] and before_check['im_receipts']==0 and before_check['placement']==before and (before_check['signed'] is None)==(where=='prepare'),'COLD_CUT');rt.emit('observation',{phase+'_cut':before_check});proc,entry,rc=launch(frame);os.close(rc)
                try:
                    with TemporaryDirectory(dir=im._directory,prefix='recovery-browser-') as tmp:
                        path=Path(tmp);sh=path/'run.sh';shutil.copyfile(QA/'a02-web/im_start.sh',sh);shutil.copyfile(HERE/'browser.py',path/'im_ui_test.py');j=path/'jail';j.mkdir();pins={k:hashlib.sha256((ROOT/'de-server/tenant'/v).read_bytes()).hexdigest() for k,v in {'/handoff':'handoff.html','/handoff.js':'handoff.js','/app.js':'app.js'}.items()};z=sp.run(['unshare','--mount','--propagation','private','--pid','--fork','--kill-child','/bin/bash',str(sh),'browser',str(j)],input=json.dumps(entry|dict(id=op,org=org,emp=employee,phase=phase,pins=pins)).encode(),capture_output=True,timeout=45,env=env);br=json.loads(z.stdout);
                        if z.returncode:rt.emit('observation',{'browser_stop':br})
                        need(z.returncode==0 and br.get('status')=='PASS','BROWSER_'+str(br.get('stage','')).upper());after=snap(op,employee);need(after['local'][1]==('claiming' if where=='prepare' else 'prepared') and all(before_check[k]==after[k] for k in ('anchor','authority','signed','registry_sha','placement','im_receipts','wire')),'OBSERVATION_ONLY');records.append(dict(phase=phase,employee=employee,id=op,exit=-9,ack_received=False,browser=br,after=after));rt.emit('observation',{phase+'_recovery':records[-1]})
                finally:
                    if proc.poll() is None:proc.terminate();proc.wait(6)
            need(wire.read_text().splitlines()==['placement_get:200']*4 and old.read_db(im)==before,'FINAL_NO_MOVE');rt.emit('observation',dict(initial=before));
    need(not root.exists(),'CLEAN');rt.mark('private_state_removed');rt.emit('result',dict(status='PASS',interruptions=2,explicit_checks=2,guarded_posts=0,receipt_gets=0,original_placement_reads=4,messages=0,models=0,formal_release=False))
if __name__=='__main__':
    try:main(*sys.argv[1:])
    except Exception as e:rt.emit('error',dict(stage=rt.phase,code=rt.safe_code(e),sites=[f'{Path(f.filename).name}:{f.lineno}' for f in traceback.extract_tb(e.__traceback__)[-4:]]));sys.exit(2)
