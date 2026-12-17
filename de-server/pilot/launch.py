"""Windows interactive sales pilot. Two disposable private member views, one installed employee."""
from contextlib import ExitStack
import hashlib, json, os, re, secrets, subprocess as sp, sys, tempfile, threading, time, webbrowser
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[1];QA=ROOT/'qa/validation'
sys.path[:0]=[str(HERE),str(HERE.parent/'sales'),str(ROOT/'de-server/rc1')]
import pilot_model as model, pilot_bundle as payload
from sales_member import entry
import importlib.util
spec=importlib.util.spec_from_file_location('_sales_base',ROOT/'de-server/rc1/launch.py')
rc=importlib.util.module_from_spec(spec);spec.loader.exec_module(rc)
BaseTrial,make_server,t,ACTOR,EMP,need=rc.Trial,rc.make_server,rc.t,rc.ACTOR,rc.EMP,rc.need
VERSION='1.0-local-dev'
t.LIMIT=65536
RULE='仅限本次合成试用。可自由对话、起草和改写文本；只读本场周报，负责人可看总计与区域。同事仅在负责人引用确认退款口径后获净额，不给明细。不执行系统命令或外发。'

class OnlineTrial(BaseTrial):
    def trial_asset(self,name,data):
        if name=='app.js':return data+b'\n;'+(HERE/'online.js').read_bytes()
        return data
    def prepare(self,actor,org,emp,pin):
        v=self.d.store.detail(actor,org,emp)
        need(v['profile']['rules']==payload.ONLINE_RULE and v['digest']==pin,409,'ONLINE_SCOPE')
        return super().prepare(actor,org,emp,pin)

class OnlinePrivate(t.Private):
    output_limit=131072

class Trial(BaseTrial):
    def trial_asset(self,name,data):
        if name=='app.js':return data+b'\n;'+(HERE/'trial.js').read_bytes()
        return data
    def prepare(self,actor,org,emp,pin):
        v=self.d.store.detail(actor,org,emp)
        need(v['profile']['rules']==RULE and v['digest']==pin,409,'PILOT_SCOPE')
        return super().prepare(actor,org,emp,pin)
    def maintenance(self,actor,org,emp,pin,action,body):
        from store import canon
        with self.lock,self.d.store.tx(bool(action)) as db:
            self.d.store.scope(db,actor,org,True)
            need((actor,org,emp,pin)==(ACTOR,self.org,EMP,self.pin),404,'NOT_FOUND')
            self.d._candidate(db,actor,org,emp,pin)
            binding=self.runtime._binding(db,actor,org,emp)
            need(binding and binding[:3]==self.seat.binding and binding[3:5]==(self.setup['computer'],self.setup['room']),409,'TARGET_DRIFT')
            target,revision,digest,computer,room,_,_=binding
            cur=self.peer.request(dict(op='ops_read',digest=digest),timeout=25)
            if not action:return cur
            need(set(body)=={'generation','anchor'} and type(body['generation']) is int and type(body['anchor']) is str,400,'INVALID_BODY')
            need(cur['generation']==body['generation'] and cur['anchor']==body['anchor'],409,'STALE_CONTROL')
            need((cur['state']=='paused' and action=='resume') or (cur['state']=='running' and (action=='pause' or
                 (action=='upgrade' and cur['version']=='1.0.0') or (action=='rollback' and cur['version']=='1.0.1'))),409,'INVALID_TRANSITION')
            nxt={'upgrade':'1.0.1','rollback':'1.0.0'}.get(action,cur['version'])
            ticket=dict(format='de-pilot-maintain/1',target=target,revision=revision,digest=digest,computer=computer,room=room,
                        request_id=secrets.token_hex(16),expires=int(time.time())+75,action=action,version=cur['version'],
                        next=nxt,worker=(payload.ONLINE_PIN if isinstance(self,OnlineTrial) else payload.PINS[nxt])['worker'],**body)
            sig=self.d._sign(org,'sign',canon(ticket).encode())
            reg=db.execute('SELECT public FROM profile_targets WHERE org=? AND employee=?',(org,emp)).fetchone()
            need(reg and reg[0]==sig['public'],409,'SIGNER_CHANGED')
            result=self.peer.request(dict(op='ops_apply',ticket=ticket,signature=sig['signature']),timeout=65)
            need(result.get('last')==dict(action=action,request_id=ticket['request_id'],generation=cur['generation']+1,version=nxt)
                 and result['storage']==cur['storage'] and result['anchor']==cur['anchor'],409,'OPERATION_UNKNOWN')
            return result
    def peer_entry(self,org,emp,pin,url):
        need((org,emp,pin,url)==(self.org,EMP,self.pin,self.web.origin+'/'),403,'FORBIDDEN')
        with self.other.bootstrap_lock:
            token=secrets.token_urlsafe(32);self.other.ticket=(token,time.monotonic()+20)
            return self.other.origin+'/enter/'+token

class Transport:
    """Registered single-seat transport. No browser-controlled target or command."""
    user=t.USER
    provider=None
    def __init__(self,peer,org):
        self.peer,self.org=peer,org
        self.calls=[];self.pin=self.binding=None

    def call(self,op,target,revision,digest,**fields):
        need(op in ('authorize','apply','inspect','activate','presence','retire','retire_status') and
             (target['tenant'],target['employee'],target['workspace'],target['host'])==(self.org,EMP,t.WORKSPACE,t.HOST)
             and type(revision) is int and revision>0,409,'TARGET_MISMATCH')
        need(self.binding is None if op=='authorize' else self.binding==(target,revision,digest),409,'TARGET_MISMATCH')
        entry=dict(op=op,digest=digest);self.calls.append(entry)
        if op=='retire' and self.provider:self.provider.close()
        result=self.peer.request(dict(op=op,target=target,revision=revision,digest=digest,**fields),timeout=62)
        entry['ack']=True
        return result


def script(nonce,online=False):
    mode='online-web' if online else 'member-web'
    need(re.fullmatch('[a-f0-9]{16}',nonce),409,'GUEST_INPUT')
    template=(QA/'a02-web/namespace.sh').read_text(encoding='utf8')
    return t.exact_replace(template,'qa/validation/a02-web/scenario.py "$1"',
                           f'de-server/pilot/seat.py "$1" {nonce} {mode} <&8').encode()


def departure_rows(store):
    with store.tx() as db:
        return [dict(employee=r[0],request_id=r[1],state=r[2],checks=json.loads(r[3]))
                for r in db.execute('SELECT employee,request_id,state,checks FROM departures')]

def run(smoke=False,online=False):
    if smoke and online:raise ValueError('ONLINE_INTERACTIVE_ONLY')
    nonce=secrets.token_hex(8);org='windows-chat-'+nonce
    rec=dict(version=VERSION,mode='browser-smoke' if smoke else 'interactive',private={},private_phases=[],windows={},cleanup={},exit=2)
    dest=QA/'pilot-v1/evidence'/nonce;dest.mkdir(parents=True)
    print('pilot evidence:',dest.relative_to(ROOT).as_posix(),flush=True)
    peer=None;unit='weyai-tenant-runtime-'+nonce+'.scope'
    wsl=[str(Path(os.environ['SystemRoot'])/'System32/wsl.exe'),'-d','Ubuntu-22.04']
    root=wsl+['-u','root','--cd',str(ROOT),'--exec',*t.WSL_ENV]
    stage='package_and_local_model'
    try:
        if online:
            stage='online_configuration';rec['version']='1.0-online-dev'
            from online_model import Online,config_root
            payload.read_online();remote=Online(config_root(ROOT),dest)
            rec['online_model']=remote.stats
            print('在线模式：gpt-6.2-sol | 不使用 Ollama 和样例表 | 最多 4 次，仅发送消息时调用。',flush=True)
        else:
            payload.read();payload.read('1.0.1');models=ExitStack();local=models.enter_context(model.local())
        stage='isolated_seat'
        peer=(OnlinePrivate if online else t.Private)(root,unit,script(nonce,online),rec,lifetime=490 if smoke else 1800)
        setup=peer.receive(110);need(set(setup)=={'computer','room','other','port'},409,'SETUP')
        rec['roster']=dict(computer=setup['computer'],room=setup['room'],other=setup['other'],employee=EMP,owner=t.OWNER,tenant=org)
        stage='workbench'
        with tempfile.TemporaryDirectory(dir=dest,prefix='private-') as tmp,ExitStack() as stack:
            tmp=Path(tmp);store=t.Employees(tmp/'control.sqlite')
            store.provision(org,'v1.0 · 销售数字员工 · 本机开发版',t.WORKSPACE,ACTOR)
            store.resource(org,'owner',t.OWNER,'试用负责人');store.resource(org,'host',t.HOST,'本机已登记 WSL')
            p=dict(name='销售数字员工',owner=t.OWNER,host=t.HOST,groups=[],plugins=[],skills=[],
                   agent='直接回答当前问题。请按用户要求写作，默认使用简短中文。',soul='你是协助同事的销售员工。',rules=payload.ONLINE_RULE if online else RULE,memory='仅本地使用的试用记忆')
            store.save(ACTOR,org,EMP,0,p);seat=Transport(peer,org);delivery=t.Delivery(store,seat)
            web=stack.enter_context(entry(peer,rec.setdefault('member_entry',{}),t.OWNER))
            trial=(OnlineTrial if online else Trial)(delivery,seat,peer,setup,org,web)
            trial.runtime=t.RuntimeGate(delivery)
            if online:seat.provider=remote
            else:trial.other=stack.enter_context(entry(peer,rec.setdefault('peer_entry',{}),'A-peer'))
            srv,grant=make_server(store,ACTOR,0,delivery=delivery,local_trial=trial)
            origin='http://127.0.0.1:'+str(srv.server_port);url=origin+'/#'+grant
            th=threading.Thread(target=srv.serve_forever,daemon=True);th.start()
            stack.callback(srv.server_close);stack.callback(th.join,5);stack.callback(srv.shutdown)
            stop=threading.Event()
            if online:stats=remote.stats
            else:stats=rec['local_model']=dict(name=model.MODEL,digest=model.PIN,accepted=0,remote_calls=0)
            stage='interaction'
            def pump():
                while not stop.wait(.12):
                    if not trial.pin:continue
                    try:
                        q=peer.request({'op':'model_take'},timeout=5).get('work')
                        if q is None:continue
                        try:
                            if online:ans=remote.infer(q)
                            else:ans=model.infer(local,q['messages']);stats['accepted']+=1
                        except Exception as e:
                            ans=None;stats['error']=t.safe(e)
                            if online:
                                code=str(e) if type(e) is ValueError and re.fullmatch('[A-Z_0-9]{3,48}',str(e)) else 'ONLINE_FAILURE'
                                stats['error']=code;print('在线请求未成功：',code,'；未重试。',flush=True)
                        if online:print('本场已占用在线请求：',len(stats['attempts']),'/ 4',flush=True)
                        peer.request(dict(op='model_finish',id=q['id'],answer=ans),timeout=6)
                    except Exception as e:stats['channel_error']=t.safe(e);return
            poll=threading.Thread(target=pump,daemon=True);poll.start()
            try:
                if smoke:
                    sys.path.insert(0,str(QA/'pilot-v1'));from pilot_browser import exercise
                    rec['browser']=exercise(origin,grant,web.origin,trial.other.origin,setup['room'],nonce,tmp,rec)
                else:
                    label='在线 gpt-6.2-sol' if online else '本机 Ollama'
                    print('v1.0 本机开发版 · DE-Server / DE-IM 就绪，入职后启动 DE-Client | '+label+' | 已准备。保持窗口开启；按 Enter 停止并清理本场。',flush=True)
                    if not webbrowser.open(url):raise ValueError('BROWSER_OPEN_FAILED')
                    input()
            finally:
                stop.set()
                if online:remote.close()
                poll.join(25)
                if online:rec['cleanup']['online_bridge']=not poll.is_alive()
                if poll.is_alive():raise ValueError('MODEL_BRIDGE_STOP')
                rec['windows']['calls']=seat.calls;rec['pin']=seat.pin;rec['windows']['control']=t.read_control(store)
                rec['windows']['departures']=departure_rows(store)
        stage='cleanup';peer.close();rec['closed']=True;rec['exit']=0
    except (Exception,KeyboardInterrupt) as e:
        code='MODEL_CONFIG' if str(e)=='MODEL_CONFIG' else t.safe(e)
        rec['error']=dict(stage=stage,code=code);print('三端启动:',stage,code,flush=True)
        if code=='MODEL_CONFIG':print('请将套件解压在 WeyAi-DE 的 dist 下，使用项目已有 .env.test.local；不要把配置放进套件。')
        if code in ('OLLAMA_MISSING','MODELS_NOT_FOUND','LOCAL_MODEL_NOT_INSTALLED'):
            print('未找到本机 Ollama 或指定的 qwen2.5:1.5b。可重新启动选择 3 使用在线模型（可能计费），不会自动切换。')
    finally:
        if peer and not rec.get('closed'):
            try:peer.close()
            except Exception:pass
        if peer:
            try:t._check_cleanup(root,unit,rec.get('mount_namespace'));rec['cleanup']['scope']=True
            except Exception:rec['exit']=2
            rec['cleanup']['slot']=bool(rec['cleanup'].get('scope') and rec.get('private_result',{}).get('status')=='CLEAN')
        if 'tmp' in locals():rec['cleanup']['windows']=not tmp.exists()
        if rec['exit']==0 and not (rec.get('private_exit')==0 and all(rec['cleanup'].get(k) for k in ('slot','scope','windows'))):rec['exit']=2
        if 'models' in locals():
            try:models.close();rec['cleanup']['local_model']=True
            except Exception:rec['exit']=2;rec['cleanup']['local_model']=False
        if smoke and rec['exit']==0:
            try:
                from pilot_browser import reconcile
                reconcile(rec);rec['pilot_verified']=True
            except Exception as e:rec['exit']=2;rec['error']=dict(stage='audit',code=t.safe(e))
        (dest/'receipt.json').write_text(json.dumps(rec,ensure_ascii=False,indent=2)+'\n',encoding='utf8');print('PILOT_RESULT',rec['exit'],rec.get('error'),flush=True)
    return rec['exit']
if __name__=='__main__':
    if sys.argv[1:] not in ([],['--smoke'],['--online']):sys.exit(2)
    sys.exit(run(sys.argv[1:]==['--smoke'],sys.argv[1:]==['--online']))