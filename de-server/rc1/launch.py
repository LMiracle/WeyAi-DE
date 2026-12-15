"""Local interactive workspace candidate. No existing tenant, shared service or external model is used."""
import argparse,hashlib,importlib.util,json,os,re,secrets,shutil,subprocess as sp,sys,tempfile,threading,time,webbrowser
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[1];QA=ROOT/'qa/validation';sys.path.insert(0,str(HERE));import model,payload
spec=importlib.util.spec_from_file_location('private_transport',QA/'tenant-single-console/run.py');t=importlib.util.module_from_spec(spec);spec.loader.exec_module(t)
from web import make_server
from store import Problem,need
from member import entry
from contextlib import ExitStack
VERSION='0.1-rc1';ACTOR='rc1-operator';EMP=t.EMPLOYEE
class Trial:
    def __init__(self,d,seat,peer,setup,org,web):self.d=d;self.seat=seat;self.peer=peer;self.setup=setup;self.org=org;self.web=web;self.started=False;self.pin=None;self.lock=threading.Lock()
    def available(self,actor,org,emp,v):return actor==ACTOR and (org,emp)==(self.org,EMP) and not self.started and bool(v.get('digest'))
    def prepare(self,actor,org,emp,pin):
        with self.lock:
            v=self.d.store.detail(actor,org,emp);need(self.available(actor,org,emp,v) and pin==v['digest'],409,'TRIAL_NOT_AVAILABLE');p=v['profile'];need((p['owner'],p['host'])==(t.OWNER,t.HOST) and not any(p[k] for k in ('groups','plugins','skills')),409,'TEXT_ONLY_PROFILE_REQUIRED');self.started=True
            a=self.d.authorize(actor,org,emp,pin);self.seat.binding=(a['target'],a['revision'],pin);self.seat.pin=pin;need(self.peer.request(dict(op='bind',approval=a))=={'bound':True},409,'TARGET_AUTH_REQUIRED');t.RuntimeGate(self.d).prepare(actor,org,emp,pin,self.setup['computer'],self.setup['room'],self.web.origin+'/');self.pin=pin;return dict(digest=pin,prepared=True)
    def member_entry(self,org,emp,pin,url):
        need((org,emp,pin,url)==(self.org,EMP,self.pin,self.web.origin+'/'),403,'FORBIDDEN')
        with self.web.bootstrap_lock:
            token=secrets.token_urlsafe(32);self.web.ticket=(token,time.monotonic()+20);return self.web.origin+'/enter/'+token
class Transport(t.SeatTransport):
    def call(self,op,target,revision,digest,**fields):
        need(target['tenant']==self.org and target['employee']==EMP and target['workspace']==t.WORKSPACE and target['host']==t.HOST and type(revision) is int and revision>0,409,'TARGET_MISMATCH');entry=dict(op=op,digest=digest)
        if op in ('activate','presence'):
            need(self.binding==(target,revision,digest),409,'TARGET_MISMATCH');self.calls.append(entry);v=self.peer.request(dict(op=op,target=target,revision=revision,digest=digest,**fields))
        else:
            need(op in ('authorize','apply','inspect') and (self.binding is None if op=='authorize' else self.binding==(target,revision,digest)),409,'TARGET_MISMATCH');self.calls.append(entry)
            if op=='apply' and getattr(self,'test_refusals',False):
                checks={}
                for label,other,changed in [('wrong_host',target|{'host':'other-test-host'},fields),('tampered_body',target,fields|{'body':fields['body']|{'config_sha256':'0'*64}})]:
                    try:t.WslTarget.call(self,op,other,revision,digest,**changed)
                    except Problem as e:need(e.code=='NOT_APPROVED',409,'RC1_NEGATIVE_FAILED');checks[label]=e.code
                    else:raise Problem(409,'RC1_NEGATIVE_FAILED')
                # The actual receiver remains inactive after both rejections, not merely an error in the UI.
                try:t.WslTarget.call(self,'inspect',target,revision,digest)
                except Problem as e:need(e.code=='TARGET_NOT_ACTIVE',409,'RC1_NEGATIVE_FAILED');checks['after']='inactive'
                else:raise Problem(409,'RC1_NEGATIVE_FAILED')
                self.record['preinstall_refusals']=checks
            v=t.WslTarget.call(self,op,target,revision,digest,**fields)
        entry['ack']=True;return v

def run(smoke=False):
    nonce=secrets.token_hex(8);org='windows-chat-'+nonce;rec=dict(version=VERSION,mode='browser-smoke' if smoke else 'interactive',private={},private_phases=[],windows={},cleanup={},exit=2);dest=QA/'rc1-first-chat/evidence'/nonce;dest.mkdir(parents=True);print('rc1 evidence:',dest.relative_to(ROOT).as_posix(),flush=True);base=peer=None;unit='weyai-tenant-runtime-'+nonce+'.scope';wsl=[str(Path(os.environ['SystemRoot'])/'System32/wsl.exe'),'-d','Ubuntu-22.04'];user=wsl+['-u',t.USER,'--cd','/','--exec'];root=wsl+['-u','root','--cd',str(ROOT),'--exec',*t.WSL_ENV];stage='package_and_local_model'
    try:
        payload.read();model.check_model();stage='isolated_seat';need(sp.check_output(user+['/usr/bin/id','-u'],timeout=15).strip()==b'65534',409,'WSL_ACCOUNT');base=sp.check_output(user+['/usr/bin/mktemp','-d','/tmp/weyde-profile-XXXXXXXXXX'],timeout=12).decode().strip();duration=285 if smoke else 1800;script=t.shell(base,nonce,True).replace(b'qa/validation/tenant-single-console/private_seat.py',b'de-server/rc1/seat.py');peer=t.Private(root,unit,script,rec,lifetime=duration);setup=peer.receive(95);need(set(setup)=={'computer','room','port'},409,'SETUP');rec['roster']=dict(computer=setup['computer'],room=setup['room'],employee=EMP,owner=t.OWNER,tenant=org);stage='workbench'
        with tempfile.TemporaryDirectory(dir=dest,prefix='private-') as tmp,ExitStack() as stack:
            tmp=Path(tmp);store=t.Employees(tmp/'control.sqlite');store.provision(org,'RC1 单员工体验',t.WORKSPACE,ACTOR);store.resource(org,'owner',t.OWNER,'试用负责人');store.resource(org,'host',t.HOST,'本机已登记 WSL');p=dict(name='销售数字员工',owner=t.OWNER,host=t.HOST,groups=[],plugins=[],skills=[],agent='用简短中文直接回答当前问题。',soul='你是协助同事的销售员工。',rules='不执行写操作；没有工具或数据时如实说明。',memory='仅本地使用的试用记忆');store.save(ACTOR,org,EMP,0,p);seat=Transport(t.USER,base,peer,org,rec['windows']);seat.test_refusals=smoke;delivery=t.Delivery(store,seat);web=stack.enter_context(entry(peer,rec.setdefault('member_entry',{})));trial=Trial(delivery,seat,peer,setup,org,web);srv,grant=make_server(store,ACTOR,0,delivery=delivery,local_trial=trial);origin='http://127.0.0.1:'+str(srv.server_port);url=origin+'/#'+grant;th=threading.Thread(target=srv.serve_forever,daemon=True);th.start();stack.callback(srv.server_close);stack.callback(th.join,5);stack.callback(srv.shutdown);stop=threading.Event();stats=rec['local_model']=dict(name=model.MODEL,digest=model.PIN,accepted=0,remote_calls=0);stage='interaction'
            def pump():
                while not stop.wait(.12):
                    if not trial.pin:continue
                    try:
                        q=peer.request({'op':'model_take'},timeout=5).get('work')
                        if q is None:continue
                        try:ans=model.infer(q['messages']);stats['accepted']+=1
                        except Exception as e:ans=None;stats['error']=t.safe(e)
                        peer.request(dict(op='model_finish',id=q['id'],answer=ans),timeout=6)
                    except Exception as e:stats['channel_error']=t.safe(e);return
            poll=threading.Thread(target=pump,daemon=True);poll.start()
            try:
                if smoke:
                    sys.path.insert(0,str(QA/'rc1-first-chat'));from browser import exercise
                    rec['browser']=exercise(origin,grant,web.origin,setup['room'],nonce,tmp,rec)
                else:
                    print('v0.1-rc1 | 本机 Ollama | 已准备。保持窗口开启；按 Enter 停止并清理本场。',flush=True);webbrowser.open(url);input()
                rec['windows']['control']=t.read_control(store);rec['windows']['calls']=seat.calls;rec['pin']=seat.pin
            finally:stop.set();poll.join(25)
        stage='cleanup';peer.close();rec['closed']=True;rec['exit']=0
    except (Exception,KeyboardInterrupt) as e:rec['error']=dict(stage=stage,code=t.safe(e));print('RC1:',stage,t.safe(e),flush=True)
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
        if smoke and rec['exit']==0:
            try:
                b=rec['browser'];o=rec['private'];pin=rec['pin'];mid=b['origin'];rid=b['reply'];pair=o['native']['sql'];need(pair==o['native']['member'] and [(x['id'],x['quote'],x['author'],x['sha']) for x in pair]==[(mid,None,t.OWNER,b['question_sha']),(rid,mid,EMP,b['answer_sha'])] and o['ready']['digest']==pin==o['worker']['digest'] and o['worker_sql']==dict(claims=[[mid]],anchor=[[rid]]) and o['model']['answers']==[b['answer_sha']] and stats['accepted']==o['model']['requests']==1 and [c['op'] for c in seat.calls if c['op'] in ('apply','activate')]==['apply','activate'] and o['worker_gone'],409,'EVIDENCE_JOIN');rec['first_chat_verified']=True
            except Exception as e:rec['exit']=2;rec['error']=dict(stage='audit',code=t.safe(e))
        (dest/'receipt.json').write_text(json.dumps(rec,ensure_ascii=False,indent=2)+'\n',encoding='utf8');print('RC1_RESULT',rec['exit'],rec.get('error'),flush=True)
    return rec['exit']
if __name__=='__main__':sys.exit(run(sys.argv[1:]==['--smoke']))
