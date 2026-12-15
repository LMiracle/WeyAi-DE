"""Same-run onboarding contract with native DE-IM, both brokers, and DSH.
Only the local Linux adapter and the model peer are test substitutes. No browser.
"""
from contextlib import ExitStack, closing, contextmanager
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
import json,os,re,stat,subprocess as sp,sys,time,traceback
HERE=Path(__file__).resolve().parent;QA=HERE.parent;ROOT=HERE.parents[2]
sys.path[:0]=[str(QA/'tenant-departure'),str(ROOT/'de-server/tenant'),str(ROOT/'de-client/service')]
import fixture as f
from employees import Employees
from runtime_gate import RuntimeGate
from tenant_delivery import Delivery,run_json
D=f.load('pair_net_driver',QA/'tenant-departure/scenario.py');rt=f.rt;need=rt.need

@contextmanager
def fresh_im():
    g=rt.g_im;prepare=g._prepare;provision=g._Company._provision
    def compose(helper,d):
        prepare(helper,d)
        host=d/'host.fixture';s=host.read_text();needle="  stage = 'group_seed'";need(s.count(needle)==1,'HOST_TEMPLATE');s=s.replace(needle,"  await pool.query(readFileSync(new URL('./employee-targeted-pair.sql', import.meta.url), 'utf8'))\n"+needle)
        a="app.use('/api',api); app.use('/runtime',runtimeRouter)";need(s.count(a)==1,'ROUTE_TEMPLATE')
        s=s.replace('import {readFileSync,writeSync}', 'import {appendFileSync,readFileSync,writeSync}').replace(a,r'''app.use((req,res,next)=>{if(req.method==='POST'&& /^\/api\/(?:de\/employees\/A-sales\/pair|conversations\/direct|computers\/pair|computers\/heartbeat)$/.test(req.path)){const path=req.path;res.once('finish',()=>appendFileSync('../home/pair-wire',JSON.stringify([path,res.statusCode])+'\n',{mode:0o600}))}next()}); '''+a);host.write_text(s)
        launcher=d/'resident.sh';s=launcher.read_text();a='\nstage=postgres\n';b='stage=im_host\n';need(s.count(a)==s.count(b)==1,'SHELL_TEMPLATE');launcher.write_text(s.replace(a,'\n(cd "$M/test"; git apply --check "$project/de-im/patches/employee-targeted-pair.patch"; git apply "$project/de-im/patches/employee-targeted-pair.patch")\ncp "$project/de-im/migrations/employee-targeted-pair.sql" "$M/test/employee-targeted-pair.sql"\n'+a).replace(b,b+'export DE_EMPLOYEE_TARGETED_PAIR=1\n'))
    def without_dm(im):
        im.dm=None;im.group=None
        need(im._query("SELECT to_json(count(*)) FROM conversations WHERE company_id='A' AND kind='direct'")==0,'PREEXISTING_DIRECT_ROOM')
    g._prepare=compose;g._Company._provision=without_dm
    try:
        with g.company() as im:yield im
    finally:g._prepare=prepare;g._Company._provision=provision

class Transport:
    def __init__(self,seat):self.seat=seat;self.user=seat.user;self.ops=[];self.pair_id=None
    def call(self,op,t,rev,pin,**extra):
        self.ops.append(op)
        if op not in ('pair','pair_status'):return self.seat.call(op,t,rev,pin,**extra)
        need(t['tenant']==f.ORG and t['employee']==self.seat.employee,'PAIR_TARGET');q=extra['ticket'];self.pair_id=q['request_id']
        cmd=[*rt.w.kernel_root(),'--bind',str(self.seat.home),'/seat','--chdir','/seat','--setenv','HOME','/seat','--perms','0755','--dir','/run','--perms','0755','--dir','/run/weyai-de','--ro-bind',str(self.seat.sock_dir.parent),'/run/weyai-de','--ro-bind',str(f.RECEIVER),'/receiver.py','--',*rt.w.DROP,'/usr/bin/python3','-IB','/receiver.py']
        return run_json(cmd,rt.encode(dict(op=op,target=t,revision=rev,digest=pin,**extra)),'PAIR_TRANSPORT',timeout=55)

@contextmanager
def pairing_listener(root,seat):
    shell=(QA/'tenant-departure/broker-root.sh').read_text();needle='exec /usr/bin/python3 -IB /usr/lib/weyai-de/tenant-service/tenant_activation.py';need(shell.count(needle)==1,'PAIR_LAUNCH_TEMPLATE');script=root/'pair.sh';script.write_text(shell.replace(needle,needle.replace('tenant_activation','tenant_pairing')))
    path=seat.sock_dir.parent/'pair'/(seat.key+'.sock')
    with sp.Popen(['/usr/bin/unshare','--mount','--propagation','private','--','/bin/bash',str(script),str(seat.jail),f.ORG,seat.employee],env=rt.w.ENV|{'QA_STRICT_LAUNCH':'1'},stdin=sp.DEVNULL,stdout=sp.DEVNULL,stderr=sp.DEVNULL) as proc:
        try:
            end=time.monotonic()+10
            while not path.is_socket():need(proc.poll() is None and time.monotonic()<end,'PAIR_LISTENER_NOT_READY');time.sleep(.05)
            st=path.lstat();need(st.st_uid==seat.uid and stat.S_IMODE(st.st_mode)==0o600,'PAIR_PEER_MODE');yield
        finally:
            if proc.poll() is None:proc.terminate()
            proc.wait(12);need(proc.returncode==0 and not path.exists(),'PAIR_LISTENER_CLEANUP')

def exercise(root,jail,seat,im,profile,model_port,calls):
    os.environ['PATH']=str(rt.seats.NODE.parent)+':'+os.environ['PATH'];transport=Transport(seat);store=Employees(root/'control.sqlite');d=Delivery(store,transport);gate=RuntimeGate(d)
    org,emp,owner=f.ORG,seat.employee,f.OWNER;actor=f.ADMIN
    store.provision(org,'Pairing QA',f.WORKSPACE,actor);store.resource(org,'owner',owner,'负责人');store.resource(org,'host',rt.HOST,'临时主机');store.save(actor,org,emp,0,profile.fields);pin=store.freeze(actor,org,emp,1)['digest'];approval=d.authorize(actor,org,emp,pin);origin=f'http://127.0.0.1:{im.port}/';gate.pairing.allow(actor,org,emp,pin,origin)
    base=seat.registry;key=seat.key;target=approval['target'];imbase=origin[:-1]
    (seat.sock_dir.parent/'pair').mkdir(mode=0o755);(seat.sock_dir.parent/'pair').chmod(0o755)
    for leaf in ('tenant_pairing.py','tenant_pairing_im.py'):f.private_file(jail/'usr-fixture/lib/weyai-de/tenant-service'/leaf,(f.SERVICE/leaf).read_bytes(),0o444)
    cfg=dict(target=target,revision=1,digest=pin,owner=owner,public=approval['public'],im_base=imbase,model_base=f'http://127.0.0.1:{model_port}/v1',user=seat.user)
    f.private_file(base/(key+'.pair-approval'),rt.encode(cfg));f.private_file(base/(key+'.im-manage'),im.owner.encode());f.private_file(base/(key+'.im-member'),im._tokens[owner].encode())
    query="SELECT coalesce(json_object_agg(id,computer_id),'{}'::json) FROM participants WHERE company_id='A' AND kind='agent' AND departed_at IS NULL;"
    initial=im._query(query);need(initial=={'A-sales':None,'A-finance':None} and not (base/(key+'.device')).exists(),'PAIR_BASELINE');rt.emit('observation',{'before':dict(placements=initial,dm_count=0,local_device=False)})
    # A separate fixed host supervisor waits for the broker's final publication.
    # It starts only the predeclared activation listener, never the agent itself.
    from threading import Event,Thread
    stop=Event();listener_errors=[]
    def activation_service():
        try:
            while not (base/(key+'.pair-done')).is_file():
                if stop.wait(.01):return
            with seat.broker(True):stop.wait(120)
        except Exception as exc:listener_errors.append(rt.safe_code(exc))
    with pairing_listener(root,seat),f.activation.console_server(d) as (port,grant):
        th=Thread(target=activation_service,daemon=True);th.start()
        try:
            rt.mark('one_browser_onboard_and_chat')
            prior=f.load('pair_web_guest',QA/'tenant-windows-chat/guest.py')
            seat.room=seat.computer=None;seat.digest=pin
            code,ui=prior.browser(root,port,grant,seat,im,pair_onboard=True,actor=actor)
            need(code==0 and ui.get('confirmed')==1 and ui['activate_posts']==ui['message_posts']==1 and ui['quote_jump'] is True,'BROWSER_PAIRING_CHAT')
            with store.tx() as db:
                entry=db.execute('SELECT computer,room FROM runtime_entries WHERE org=? AND employee=? AND digest=?',(org,emp,pin)).fetchone();state,rid,issuer=db.execute('SELECT state,request_id,actor FROM pair_intents').fetchone()
            computer,room=entry;need(state=='verified' and rid==transport.pair_id and issuer==actor,'PAIR_CONTROL_JOIN');im.dm=room
            led=im._query("SELECT coalesce(json_agg(json_build_array(company_id,employee_id,owner_id,instance,computer_id,request_id,actor_id)),'[]'::json) FROM de_employee_targeted_pair;");need(led==[[f.WORKSPACE,emp,owner,target['instance'],computer,rid,rt.g_im.ADMIN]],'PAIR_SQL_JOIN');im._verify_room(room,'direct',(emp,owner));need(im._query(query)=={'A-sales':computer,'A-finance':None},'SIBLING_CHANGED')
            actual=json.loads((base/(key+'.json')).read_bytes());need(actual['computer']==computer and actual['room']==room and actual['target']==target and actual['digest']==pin,'TARGET_REGISTRATION');need(stat.S_IMODE((base/(key+'.device')).lstat().st_mode)==0o600,'DEVICE_FILE');done=json.loads((base/(key+'.pair-done')).read_bytes())['receipt'];need(done['request_id']==rid and done['computer']==computer and done['room']==room,'PAIR_DONE');rt.emit('observation',{'paired':dict(device=computer,room=room,request_id=rid,owner=owner,origin=origin,ledger=led,placements=im._query(query),credential_mode='0600')})
            rt.mark('fresh_worker_heartbeat');live=gate.observe(actor,org,emp,seen=pin)
            need((ui['computer'],ui['room'])==(computer,room),'BROWSER_CONTROL_JOIN')
            need(live.get('im_online') is True and live['computer']==computer and live['revision']==1,'NO_HEARTBEAT');observed=rt.device_state(im,computer);need(observed['computer']==computer and observed['employee']==emp and observed['daemon_version']=='weyai-tenant/1','HEARTBEAT_DB');rt.emit('observation',{'heartbeat':observed})
            rt.mark('owner_dm');mid=ui['origin'];pair=D.await_history(im,room,mid);need(pair[1]['id']==ui['reply'] and pair[1]['quote']==mid and len(calls)==1 and calls[0]['status']=='accepted','QUOTE_JOIN');rt.emit('observation',{'member_history_and_sql':pair,'receiver_order':transport.ops})
            rows=[json.loads(s) for s in (im._directory/'home/pair-wire').read_text().splitlines()];rt.emit('observation',{'wire':rows});need(rows.count(['/api/de/employees/A-sales/pair',201])==1 and rows.count(['/api/conversations/direct',201])==1 and ['/api/computers/heartbeat',200] in rows and not any(p=='/api/computers/pair' for p,c in rows),'NATIVE_WIRE')
        finally:
            stop.set();th.join(25);need(not th.is_alive() and not listener_errors,'ACTIVATION_SUPERVISOR')

def main(mode,nonce):
    need(mode=='accept' and re.fullmatch('[a-f0-9]{16}',nonce) and __debug__,'MODE');rt.seats.preflight();need(Path('/proc/self/cgroup').read_text().strip()==f'0::/system.slice/weyai-tenant-runtime-{nonce}.scope','SCOPE');f.activation.ACTOR=f.ADMIN
    profile=rt.Profile(nonce);calls=[]
    with TemporaryDirectory(dir='/tmp',prefix='paired-flow-') as tmp:
        root=Path(tmp);jail=root/'jail';jail.mkdir(mode=0o755);jail.chmod(0o755);seat,_=f.prepare(jail)
        with fresh_im() as im,rt.model(profile,tuple(im._tokens.values()),calls) as port:exercise(root,jail,seat,im,profile,port,calls)
    need(not root.exists(),'CLEANUP');rt.emit('result',dict(status='PASS',native_targeted_pair=True,actual_pair_receiver_and_broker=True,strict_worker=True,model_requests=len(calls),external_calls=0,paid_calls=0,transport='private Linux adapter',browser='private Linux Chromium; product management and native IM pages',formal_release=False))
if __name__=='__main__':
    D.main=main
    try:D.run_in_seat_network(*sys.argv[1:])
    except Exception as ex:rt.emit('error',dict(stage=rt.phase,code=rt.safe_code(ex),sites=[f'{Path(z.filename).name}:{z.lineno}' for z in traceback.extract_tb(ex.__traceback__)[-6:]]));sys.exit(2)
