"""Two real device placements, separate signed slots and concurrent passive observers, one room."""
from contextlib import ExitStack,closing,contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
import json,os,re,sqlite3,subprocess as sp,sys,time,traceback
HERE=Path(__file__).resolve().parent;QA=HERE.parent;ROOT=HERE.parents[2];sys.path[:0]=[str(QA/'tenant-route-observe'),str(QA/'tenant-departure'),str(ROOT/'de-server/tenant')]
import native_case as single
import fixture as fx
from employees import Employees
from group_routing import GroupRouting
from runtime_gate import RuntimeGate
rt=single.rt;w=rt.w;need=rt.need;IDS=('A-sales','A-finance');OWNERS=('A-backup','A-peer')
CASES=(('split','财务，请核对本周退款；销售，请统计本周销售',(('work',[1]),('work',[0]))),('overlap','运营，请核对库存',(('clarify',[]),('yield',[]))),('finance_only','@A-finance 请核对退款',(('yield',[]),('work',[0]))),('chatter','今天辛苦了。',(('yield',[]),('yield',[]))))

@contextmanager
def observing(slot,b,a,secret,im,svc,node,uid):
    cmd=w.kernel_root()+['--ro-bind',str(svc),'/svc','--ro-bind',str(slot),'/profile-slot','--ro-bind',str(node),'/node','--',*[f'--reuid={uid}' if x.startswith('--reuid=') else x for x in w.DROP],'/node','/svc/observe-installed-events.mjs','--clause-indices'];boot=dict(binding=b,approval=a,device_token=secret,im_base=f'http://127.0.0.1:{im.port}')
    with sp.Popen(cmd,stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.DEVNULL,env=w.ENV,bufsize=0) as p:
        try:
            p.stdin.write(rt.encode(boot));p.stdin.close();del boot;events=rt.Events(p);need(events.read(12)=={'event':'ready','after':0},'NOT_READY');yield events
        finally:
            if p.poll() is None:p.terminate()
            try:p.wait(timeout=6)
            except sp.TimeoutExpired:p.kill();p.wait();raise ValueError('OBSERVER_STOP_TIMEOUT')

def trial(root,im,nonce):
    org,ws=rt.TENANT,rt.WORKSPACE;room=im.group;im._verify_room(room,'group',(*OWNERS,*IDS));devices={e:w.enrolled(im,dict(tenant=ws,employee=e,host=rt.HOST+'-'+e)) for e in IDS};
    def placements():return im._query("""SELECT json_object_agg(p.id,json_build_array(p.computer_id,p.runtime_assignment_id)) FROM participants p JOIN computers d ON d.id=p.computer_id AND d.company_id=p.company_id AND d.revoked_at IS NULL WHERE p.company_id='A' AND p.kind='agent' AND p.departed_at IS NULL""")
    pl=placements();need(set(pl)==set(IDS) and len({v[0] for v in pl.values()})==len({v[1] for v in pl.values()})==2 and all(pl[e][0]==devices[e][0] for e in IDS) and devices[IDS[0]][1]!=devices[IDS[1]][1],'PLACEMENTS');_,dm=im._api(OWNERS[1],'/api/conversations/direct',method='POST',body={'otherId':IDS[1]},expected=201);dms=(im.dm,im._id(dm['id']));need(dms[0]!=dms[1],'ROOM_BINDING')
    db=root/'control.sqlite';s=Employees(db);s.provision(org,'QA 双岗',ws,fx.ADMIN);s.grant(org,'local-operator','admin');s.resource(org,'host',rt.HOST,'private');s.resource(org,'group',room,'QA group');(root/'seats').mkdir();(root/'run/weyai-de/activate').mkdir(parents=True);(root/'run/weyai-de/activate').chmod(0o711);slots={};node=rt.seats.NODE;env=w.ENV|{'PATH':str(node.parent)+':'+w.ENV['PATH']};os.environ['PATH']=env['PATH'];rt.mark('enrolled_seats')
    # Only the empty, fixture-owned retirement marker directory must be searchable by both
    # receiver UIDs. Never change permissions in shared /run or bypass the product fence.
    for uid in rt.seats.UID.values():
        rt.execute_json(w.kernel_root()+['--ro-bind',str(root/'run/weyai-de/activate'),'/check','--',*[f'--reuid={uid}' if x.startswith('--reuid=') else x for x in w.DROP],'/usr/bin/python3','-IBc',"import os,json;os.stat('/check');assert os.access('/check',os.X_OK) and not os.access('/check',os.W_OK);print(json.dumps({'ok':True}))"])
    for e,owner,dm in zip(IDS,OWNERS,dms):
        uid=rt.seats.UID[e];s.resource(org,'owner',owner,owner);seat=fx.Seat(root,e,owner,uid);seat.install(s,rt.Profile(nonce).fields|dict(name=e,owner=owner,groups=[room]));RuntimeGate(seat.delivery).register(fx.ADMIN,org,e,seat.digest,devices[e][0],dm,f'http://127.0.0.1:{im.port}');slots[e]=seat
    routing=GroupRouting(s);policy=dict(mode='mentions_and_aliases',employees=[dict(id=IDS[0],aliases=['销售','运营']),dict(id=IDS[1],aliases=['财务','运营'])],contactId=IDS[0]);routing.save(fx.ADMIN,org,room,dict(revision=0,policy=policy));frozen=routing.freeze(fx.ADMIN,org,room,dict(revision=1));a=dict(group=room,route_revision=1,route_digest=frozen['digest'],expires=int(time.time())+240)
    svc=root/'svc';svc.mkdir();files=['de-client/distribution/tenant_route_receiver.py','de-client/distribution/tenant_profile_receiver.py',*['de-client/group/'+n for n in ('addressing.mjs','frozen-routing.mjs','installed-routing.mjs','observe-installed-events.mjs')]]
    for f in files:leaf=svc/Path(f).name;leaf.write_bytes((ROOT/f).read_bytes());leaf.chmod(0o444)
    svc.chmod(0o555);bindings={};acks={}
    for e in IDS:
        seat=slots[e];dev,generation=pl[e];b=dict(target=seat.approval['target'],revision=1,digest=seat.digest,public=seat.approval['public'],computer=dev,assignment=generation);bindings[e]=b;frame=dict(binding=b,approval=a);out=root/('signed-'+e);z=sp.run(['/usr/bin/python3','-IB',str(ROOT/'de-server/tenant/manage.py'),'--db',str(db),'seal-group-route',org,e,str(out)],input=rt.encode(frame),env=env,capture_output=True,timeout=10);need(z.returncode==0,'SIGN');cmd=w.kernel_root()+['--ro-bind',str(svc),'/svc','--perms','0755','--dir','/home','--perms','0755','--dir','/home/seat','--bind',str(seat.base),'/home/seat/.weyai-de-profiles','--setenv','HOME','/home/seat','--',*[f'--reuid={seat.uid}' if x.startswith('--reuid=') else x for x in w.DROP],'/usr/bin/python3','-IB','/svc/tenant_route_receiver.py','install'];ack=rt.execute_json(cmd,rt.encode(frame|dict(envelope=json.loads(out.read_bytes()))));need(ack['route_digest']==a['route_digest'] and ack['envelope_sha256']==rt.sha(out.read_bytes()),'ATTACHMENT');acks[e]=ack
    need(len({v['envelope_sha256'] for v in acks.values()})==2,'SEPARATE_ATTACHMENTS');wire=im._directory/'home/route-wire';flag=im._directory/'home/route-window';flag.touch(mode=0o400);os.chown(flag,65534,65534);im._api(OWNERS[0],'/api/auth/me');need(wire.read_text()=='other:200\n','METER_NOT_READY');wire.unlink();entries=[];meta={e:dict(uid=slots[e].uid,target=bindings[e]['target'],profile_digest=slots[e].digest,computer=pl[e][0],assignment=pl[e][1],attachment=acks[e]) for e in IDS}
    with ExitStack() as stack:
        readers={e:stack.enter_context(observing(slots[e].slot,bindings[e],a,devices[e][1],im,svc,node,slots[e].uid)) for e in IDS};rt.mark('both_readers_ready');db_before=db.read_bytes()
        for seq,(name,txt,wanted) in enumerate(CASES,1):
            rt.mark(name);mid=im.post(OWNERS[0],room,txt);rows={}
            for e,(act,indices) in zip(IDS,wanted):
                actual=readers[e].read(12);need(actual==dict(event='observed',group=room,message=mid,sequence=seq,route_digest=a['route_digest'],action=act,clauses=indices),'WRONG_DECISION');rows[e]=dict(action=actual['action'],clauses=actual['clauses'],message=actual['message'],sequence=actual['sequence'])
            record=dict(case=name,message=mid,sequence=seq,decisions=rows);entries.append(record);rt.emit('observation',{'case_'+name:record})
    flag.unlink();trace=wire.read_text().splitlines();need(trace.count('assignment:200')==trace.count('identity:200')==2 and trace.count('fixture_input:202')==len(CASES) and trace.count('events:200')>=2*(len(CASES)+1) and set(trace)<={'assignment:200','identity:200','fixture_input:202','events:200'},'NATIVE_WIRE');rt.mark('independent_readback');history=im.sql(room);need(im.view('A-peer',room)==im.view('A-backup',room)==history and [(row['id'],row['author'],row['body']) for row in history]==[(r['message'],OWNERS[0],c[1]) for r,c in zip(entries,CASES)],'MEMBER_HISTORY');seqs=im._query("SELECT json_agg(json_build_array(id,sequence) ORDER BY sequence) FROM messages WHERE company_id='A' AND conversation_id=:'room'",room=room);need(seqs==[[r['message'],r['sequence']] for r in entries] and placements()==pl and db.read_bytes()==db_before,'SQL_MISMATCH')
    for e in IDS:
        with closing(sqlite3.connect((slots[e].slot/'registration.sqlite').as_uri()+'?mode=ro',uri=True)) as chk:need(chk.execute('SELECT route_pin,leaf FROM installed_routes').fetchall()==[(a['route_digest'],acks[e]['envelope_sha256'])],'INSTALLED_TREE')
    with closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True)) as ctrl:
        need(ctrl.execute('SELECT employee,envelope_sha FROM route_issues ORDER BY employee').fetchall()==sorted((e,acks[e]['envelope_sha256']) for e in IDS) and ctrl.execute('SELECT count(*) FROM runtime_starts').fetchone()[0]==0,'ISSUE_OR_START')
    rt.emit('observation',{'dual':dict(tenant=org,workspace=ws,room=room,route_digest=a['route_digest'],contact=policy['contactId'],seats=meta,sql_ids=seqs,wire=trace,two_member_views_match=True,installed_and_issued_match=True)})

def main(mode,nonce):
    rt.seats.preflight();print('@namespace '+os.readlink('/proc/self/ns/mnt'),flush=True);cg='/system.slice/weyai-tenant-runtime-'+nonce+'.scope';need(mode=='accept' and re.fullmatch('[a-f0-9]{16}',nonce) and Path('/proc/self/cgroup').read_text().strip()=='0::'+cg and Path('/sys/fs/cgroup'+cg,'memory.swap.max').read_text().strip()=='0','SCOPE');single.install_overlay();rt.mark('private_company');old_overlay=rt.g_im._host_overlay
    # Stock two-agent fixture, not native_company(), which deliberately seeds just one agent.
    def overlay(s):return old_overlay(s).replace('import {readFileSync,writeSync}', 'import {appendFileSync,readFileSync,writeSync}')
    rt.g_im._host_overlay=overlay
    try:
        with TemporaryDirectory(prefix='dual-route-',dir='/tmp') as tmp,rt.g_im.company() as im:trial(Path(tmp),im,nonce)
    finally:rt.g_im._host_overlay=old_overlay
    need(not Path(tmp).exists(),'TEMP_REMAINS');rt.mark('private_state_removed');rt.emit('result',dict(status='PASS',human_inputs=len(CASES),seats=2,employee_sends=0,tools=0,models=0,formal_release=False))
if __name__=='__main__':
    try:main(*sys.argv[1:])
    except Exception as exc:rt.emit('error',dict(stage=rt.phase,code=rt.safe_code(exc),sites=[f'{Path(f.filename).name}:{f.lineno}' for f in traceback.extract_tb(exc.__traceback__)[-5:]]));sys.exit(2)
