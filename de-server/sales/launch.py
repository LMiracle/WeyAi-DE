"""Windows interactive sales pilot. Two disposable private member views, one installed employee."""
from contextlib import ExitStack
import hashlib, json, os, re, secrets, subprocess as sp, sys, tempfile, threading, time, webbrowser
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[1];QA=ROOT/'qa/validation'
sys.path[:0]=[str(HERE),str(ROOT/'de-server/rc1')]
import sales_model as model, sales_bundle as payload
from sales_member import entry
import importlib.util
spec=importlib.util.spec_from_file_location('_sales_base',ROOT/'de-server/rc1/launch.py')
rc=importlib.util.module_from_spec(spec);spec.loader.exec_module(rc)
BaseTrial,Transport,make_server,t,ACTOR,EMP,need=rc.Trial,rc.Transport,rc.make_server,rc.t,rc.ACTOR,rc.EMP,rc.need
VERSION='0.1-sales'
RULE='只读本场周报；负责人可看总计与区域。同事仅在负责人引用确认退款口径后获净额，不给明细。'

class Trial(BaseTrial):
    def trial_asset(self,name,data):
        if name=='app.js':return data+b'\n;'+(HERE/'trial.js').read_bytes()
        return data
    def prepare(self,actor,org,emp,pin):
        v=self.d.store.detail(actor,org,emp)
        need(v['profile']['rules']==RULE and v['digest']==pin,409,'SALES_SCOPE')
        return super().prepare(actor,org,emp,pin)
    def peer_entry(self,org,emp,pin,url):
        need((org,emp,pin,url)==(self.org,EMP,self.pin,self.web.origin+'/'),403,'FORBIDDEN')
        with self.other.bootstrap_lock:
            token=secrets.token_urlsafe(32);self.other.ticket=(token,time.monotonic()+20)
            return self.other.origin+'/enter/'+token

def run(smoke=False):
    nonce=secrets.token_hex(8);org='windows-chat-'+nonce;rec=dict(version=VERSION,mode='browser-smoke' if smoke else 'interactive',private={},private_phases=[],windows={},cleanup={},exit=2);dest=QA/'sales-v01/evidence'/nonce;dest.mkdir(parents=True);print('sales evidence:',dest.relative_to(ROOT).as_posix(),flush=True);base=peer=None;unit='weyai-tenant-runtime-'+nonce+'.scope';wsl=[str(Path(os.environ['SystemRoot'])/'System32/wsl.exe'),'-d','Ubuntu-22.04'];user=wsl+['-u',t.USER,'--cd','/','--exec'];root=wsl+['-u','root','--cd',str(ROOT),'--exec',*t.WSL_ENV];stage='package_and_local_model'
    try:
        payload.read();models=ExitStack();local=models.enter_context(model.local());stage='isolated_seat';need(sp.check_output(user+['/usr/bin/id','-u'],timeout=15).strip()==b'65534',409,'WSL_ACCOUNT');base=sp.check_output(user+['/usr/bin/mktemp','-d','/tmp/weyde-profile-XXXXXXXXXX'],timeout=12).decode().strip();duration=415 if smoke else 1800;script=t.shell(base,nonce,True).replace(b'qa/validation/tenant-single-console/private_seat.py',b'de-server/sales/seat.py');peer=t.Private(root,unit,script,rec,lifetime=duration);setup=peer.receive(95);need(set(setup)=={'computer','room','other','port'},409,'SETUP');rec['roster']=dict(computer=setup['computer'],room=setup['room'],other=setup['other'],employee=EMP,owner=t.OWNER,tenant=org);stage='workbench'
        with tempfile.TemporaryDirectory(dir=dest,prefix='private-') as tmp,ExitStack() as stack:
            tmp=Path(tmp);store=t.Employees(tmp/'control.sqlite');store.provision(org,'v0.1 销售办事 · 两个私聊',t.WORKSPACE,ACTOR);store.resource(org,'owner',t.OWNER,'试用负责人');store.resource(org,'host',t.HOST,'本机已登记 WSL');p=dict(name='销售数字员工',owner=t.OWNER,host=t.HOST,groups=[],plugins=[],skills=[],agent='用简短中文直接回答当前问题。',soul='你是协助同事的销售员工。',rules=RULE,memory='仅本地使用的试用记忆');store.save(ACTOR,org,EMP,0,p);seat=Transport(t.USER,base,peer,org,rec['windows']);seat.test_refusals=smoke;delivery=t.Delivery(store,seat);web=stack.enter_context(entry(peer,rec.setdefault('member_entry',{}),t.OWNER));trial=Trial(delivery,seat,peer,setup,org,web);trial.other=stack.enter_context(entry(peer,rec.setdefault('peer_entry',{}),'A-peer'));srv,grant=make_server(store,ACTOR,0,delivery=delivery,local_trial=trial);origin='http://127.0.0.1:'+str(srv.server_port);url=origin+'/#'+grant;th=threading.Thread(target=srv.serve_forever,daemon=True);th.start();stack.callback(srv.server_close);stack.callback(th.join,5);stack.callback(srv.shutdown);stop=threading.Event();stats=rec['local_model']=dict(name=model.MODEL,digest=model.PIN,accepted=0,remote_calls=0);stage='interaction'
            def pump():
                while not stop.wait(.12):
                    if not trial.pin:continue
                    try:
                        q=peer.request({'op':'model_take'},timeout=5).get('work')
                        if q is None:continue
                        try:ans=local.infer(q['messages']);stats['accepted']+=1
                        except Exception as e:ans=None;stats['error']=t.safe(e)
                        peer.request(dict(op='model_finish',id=q['id'],answer=ans),timeout=6)
                    except Exception as e:stats['channel_error']=t.safe(e);return
            poll=threading.Thread(target=pump,daemon=True);poll.start()
            try:
                if smoke:
                    sys.path.insert(0,str(QA/'sales-v01'));from sales_browser import exercise
                    rec['browser']=exercise(origin,grant,web.origin,trial.other.origin,setup['room'],nonce,tmp,rec)
                else:
                    print('v0.1 销售办事 | 本机 Ollama | 已准备。保持窗口开启；按 Enter 停止并清理本场。',flush=True);webbrowser.open(url);input()
            finally:
                stop.set();poll.join(25)
                rec['windows']['calls']=seat.calls;rec['pin']=seat.pin;rec['windows']['control']=t.read_control(store)
        stage='cleanup';peer.close();rec['closed']=True;rec['exit']=0
    except (Exception,KeyboardInterrupt) as e:rec['error']=dict(stage=stage,code=t.safe(e));print('销售办事:',stage,t.safe(e),flush=True)
    finally:
        if peer and not rec.get('closed'):
            try:peer.close()
            except Exception:pass
        if peer:
            try:t._check_cleanup(root,unit,rec.get('mount_namespace'));rec['cleanup']['scope']=True
            except Exception:rec['exit']=2
        if base and re.fullmatch(r'/tmp/weyde-profile-[A-Za-z0-9]{10}',base):
            v=sp.run(user+['/bin/rm','-rf','--',base],capture_output=True,timeout=15);rec['cleanup']['slot']=v.returncode==0 and sp.run(user+['/usr/bin/test','!','-e',base],capture_output=True,timeout=10).returncode==0
        if 'tmp' in locals():rec['cleanup']['windows']=not tmp.exists()
        if rec['exit']==0 and not (rec.get('private_exit')==0 and all(rec['cleanup'].get(k) for k in ('slot','scope','windows'))):rec['exit']=2
        if 'models' in locals():
            try:models.close();rec['cleanup']['local_model']=True
            except Exception:rec['exit']=2;rec['cleanup']['local_model']=False
        if smoke and rec['exit']==0:
            try:
                from sales_browser import reconcile
                reconcile(rec);rec['sales_verified']=True
            except Exception as e:rec['exit']=2;rec['error']=dict(stage='audit',code=t.safe(e))
        (dest/'receipt.json').write_text(json.dumps(rec,ensure_ascii=False,indent=2)+'\n',encoding='utf8');print('SALES_RESULT',rec['exit'],rec.get('error'),flush=True)
    return rec['exit']
if __name__=='__main__':sys.exit(run(sys.argv[1:]==['--smoke']))