from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from contextlib import closing
import json,os,re,signal,sqlite3,subprocess as sp,sys,time,traceback
HERE=Path(__file__).resolve().parent;QA=HERE.parent;ROOT=HERE.parents[2];sys.path.insert(0,str(QA/'tenant-runtime'));import scenario as rt
w=rt.w;need=rt.need

def install_overlay():
    old=rt.g_im._prepare
    def setup(helper,folder):
        old(helper,folder);sh=folder/'resident.sh';orig=sh.read_text();anchor='stage=postgres\n';need(orig.count(anchor)==1,'PATCH_ANCHOR');cmds=''
        for name in ('employee-group-membership-read.patch','employee-group-events-read.patch'):
            cmds+=f'(cd "$M/test"; git apply --check "$project/de-im/patches/{name}"; git apply "$project/de-im/patches/{name}")\n'
        sh.write_text(orig.replace(anchor,cmds+anchor));p=folder/'host.fixture';s=p.read_text();anchor="app.use('/api',api); app.use('/runtime',runtimeRouter)";need(s.count(anchor)==1,'NATIVE_OVERLAY');p.write_text(s.replace(anchor,"""app.use((req,res,next)=>{
          let armed=false;try{readFileSync('../home/route-window');armed=true}catch{}
          if(armed){const p=req.path;const label=req.method==='GET'&&p==='/api/computers/me/agents'?'assignment':req.method==='POST'&&['/api/agents/A-sales/runtime-token','/api/agents/A-finance/runtime-token'].includes(p)?'identity':req.method==='GET'&&/^\/runtime\/de-group-events\/[A-Za-z0-9_.-]+\/(?:tail|[0-9]+)$/.test(p)?'events':req.method==='POST'&&/^\/api\/conversations\/[A-Za-z0-9_.-]+\/messages$/.test(p)?'fixture_input':'other';res.once('finish',()=>appendFileSync('../home/route-wire',`${label}:${res.statusCode}\\n`,{mode:0o600}));}next();}); """+anchor))
    rt.g_im._prepare=setup

def main(mode,nonce):
    rt.seats.preflight();need(mode=='accept' and re.fullmatch('[a-f0-9]{16}',nonce),'ENTRY');print('@namespace '+os.readlink('/proc/self/ns/mnt'),flush=True);cg='/system.slice/weyai-tenant-runtime-'+nonce+'.scope';need(Path('/proc/self/cgroup').read_text().strip()=='0::'+cg and Path('/sys/fs/cgroup'+cg,'memory.swap.max').read_text().strip()=='0','SCOPE');install_overlay();rt.mark('private_company');
    with TemporaryDirectory(prefix='route-observe-',dir='/tmp') as tmp,rt.native_company() as im:
        root=Path(tmp);org,emp,ws=rt.TENANT,rt.EMPLOYEE,rt.WORKSPACE;room=im.group;dev,device=w.enrolled(im,dict(tenant=ws,employee=emp,host=rt.HOST));placement=im._query("SELECT to_json(runtime_assignment_id) FROM participants WHERE company_id='A' AND id='A-sales' AND computer_id=:'comp' AND departed_at IS NULL",comp=dev);need(isinstance(placement,str) and placement,'PLACEMENT');im._verify_room(room,'group',('A-sales','A-peer','A-backup'))
        rt.mark('signed_routes');slot,reg=rt.install_profile(root,SimpleNamespace(fields=rt.Profile(nonce).fields|dict(groups=[room])));b=reg|dict(computer=dev,assignment=placement);node=rt.seats.NODE
        from employees import Employees
        from tenant_delivery import Delivery
        from runtime_gate import RuntimeGate
        from group_routing import GroupRouting
        dbpath=root/'control.sqlite';s=Employees(dbpath);actor='local-operator';s.grant(org,actor,'admin');RuntimeGate(Delivery(s)).register(actor,org,emp,reg['digest'],dev,im.dm,f'http://127.0.0.1:{im.port}');route=GroupRouting(s);policy=dict(mode='mentions_and_aliases',employees=[dict(id=emp,aliases=['销售'])],contactId=emp);route.save(actor,org,room,dict(revision=0,policy=policy));pin=route.freeze(actor,org,room,dict(revision=1));a=dict(group=room,route_revision=1,route_digest=pin['digest'],expires=int(time.time())+240);scope=dict(binding=b,approval=a);out=root/'sealed';z=sp.run(['/usr/bin/python3','-IB',str(ROOT/'de-server/tenant/manage.py'),'--db',str(dbpath),'seal-group-route',org,emp,str(out)],input=rt.encode(scope),env=w.ENV|{'PATH':str(node.parent)+':'+w.ENV['PATH']},capture_output=True,timeout=12);need(z.returncode==0,'SIGN_CLI')
        svc=root/'svc';svc.mkdir();files=['de-client/distribution/tenant_route_receiver.py','de-client/distribution/tenant_profile_receiver.py',*['de-client/group/'+n for n in ('addressing.mjs','frozen-routing.mjs','installed-routing.mjs','observe-installed-events.mjs')]]
        for f in files:p=svc/Path(f).name;p.write_bytes((ROOT/f).read_bytes());p.chmod(0o444)
        svc.chmod(0o555);basecmd=w.kernel_root()+['--ro-bind',str(svc),'/svc','--ro-bind',str(node),'/node']; install=basecmd+['--perms','0755','--dir','/home','--perms','0755','--dir','/home/seat','--bind',str(slot.parent),'/home/seat/.weyai-de-profiles','--setenv','HOME','/home/seat','--',*w.DROP,'/usr/bin/python3','-IB','/svc/tenant_route_receiver.py','install'];ack=rt.execute_json(install,rt.encode(scope|dict(envelope=json.loads(out.read_bytes()))));need(ack['route_digest']==pin['digest'],'INSTALL_PIN');wire=im._directory/'home/route-wire';flag=im._directory/'home/route-window';flag.touch(mode=0o400);os.chown(flag,65534,65534);im._api('A-backup','/api/auth/me');need(wire.read_text()=='other:200\n','METER');wire.unlink();cmd=basecmd+['--ro-bind',str(slot),'/profile-slot','--',*w.DROP,'/node','/svc/observe-installed-events.mjs'];origins=[];observed=[];rt.mark('observe_installed');texts=['销售，请核对本周数字','谁来核对本周数字？','今天周末见。'];actions=['work','clarify','yield'];
        with sp.Popen(cmd,stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.DEVNULL,env=w.ENV,bufsize=0) as child:
            try:
                child.stdin.write(rt.encode(scope|dict(device_token=device,im_base=f'http://127.0.0.1:{im.port}')));child.stdin.close();reader=rt.Events(child);need(reader.read(12)=={'event':'ready','after':0},'NOT_READY');db_before=dbpath.read_bytes()
                for idx,(body,action) in enumerate(zip(texts,actions),1):
                    rt.mark('human_'+['role','ambiguous','chatter'][idx-1]);mid=im.post('A-backup',room,body);origins.append(mid);rec=reader.read(14);need(rec==dict(event='observed',group=room,message=mid,sequence=idx,route_digest=pin['digest'],action=action),'DECISION');observed.append(rec)
            finally:
                # Closing this disposable observer must not create or send anything.
                child.terminate()
                try:child.wait(timeout=5)
                except sp.TimeoutExpired:child.kill();child.wait();raise ValueError('STOP_TIMEOUT')
        flag.unlink();trace=wire.read_text().splitlines();need(trace.count('assignment:200')==trace.count('identity:200')==1 and trace.count('fixture_input:202')==3 and trace.count('events:200')>=4 and set(trace)<={'assignment:200','identity:200','fixture_input:202','events:200'},'OBSERVATION_WIRE');committed=im.sql(room);need(im.view('A-peer',room)==committed and [(m['id'],m['body'],m['author']) for m in committed]==[(mid,txt,'A-backup') for mid,txt in zip(origins,texts)],'NATIVE_HISTORY');with_db=im._query("SELECT json_agg(json_build_array(id,sequence) ORDER BY sequence) FROM messages WHERE company_id='A' AND conversation_id=:'room'",room=room);need(with_db==[[mid,i] for i,mid in enumerate(origins,1)],'SQL_SEQUENCE');need(db_before==dbpath.read_bytes(),'CONTROL_JOBS');
        with closing(sqlite3.connect((slot/'registration.sqlite').as_uri()+'?mode=ro',uri=True)) as db:need(db.execute('SELECT rev,route_pin,leaf FROM installed_routes').fetchall()==[(1,pin['digest'],ack['envelope_sha256'])],'TARGET_ROUTE')
        rt.emit('observation',dict(group_events=dict(scope=dict(tenant=org,workspace=ws,employee=emp,computer=dev,assignment=placement,group=room),profile_pin=reg['digest'],attachment=ack,baseline=0,observed=observed,sql_ids=with_db,wire=trace,control_unchanged=True,member_view_matches=True,stop_status=child.returncode)));rt.mark('checked_sql')
    need(not root.exists(),'TEMP_REMAINS');rt.mark('private_state_removed');rt.emit('result',dict(status='PASS',human_inputs=3,employee_sends=0,tools=0,models=0,formal_release=False))
if __name__=='__main__':
    try:main(*sys.argv[1:])
    except Exception as exc:rt.emit('error',dict(stage=rt.phase,code=rt.safe_code(exc),sites=[f'{Path(f.filename).name}:{f.lineno}' for f in traceback.extract_tb(exc.__traceback__)[-5:]]));sys.exit(2)
