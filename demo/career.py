"""Free-language sales DM and targeted offboarding. Legacy trial seats remain untouched."""
import argparse
from contextlib import ExitStack
import json,os,re,secrets,subprocess,sys,threading,time,webbrowser
from pathlib import Path

HERE=Path(__file__).resolve().parent;ROOT=HERE.parent;sys.path.insert(0,str(HERE))
import live,live_provider as model,live_web,onboard
from onboard_control import Hop,put,member_web,need
from career_admin import CareerControl,MemberGate,admin,proof_matches,CLEAN

HOME=ROOT/'qa/evidence/sales-career-demo-a'
PORTS={'start':18473,'rehearse':18475,'paid-check':18477}
Q1='我们把本次销售演练叫作青禾七号。请只回复这个代号。';Q2='刚才约定的代号是什么？只回复代号。';MARK='青禾七号'

def candidate():
    files=('career.py','career_admin.py','career_guest.py','career_seat.py','career_bootstrap.py','career_employee.py','career_release.py','career_browser.mjs','career.html','free_chat.py')
    return onboard.candidate()|{f:live.sha((HERE/f).read_bytes()) for f in files}

class Deployment:
    def __init__(self,out,mode,port):
        self.out,self.mode,self.port=out,mode,port;self.page=(HERE/'career.html').read_bytes();self.hop=Hop();self.quit=threading.Event();self.dismiss=threading.Event();self.thread=None;self.provider=self.pump=self.seat=None
        self.control=CareerControl(out,'rehearsal' if mode=='rehearse' else 'real',onboard.wsl_available(),self.start,self.retire)
    def start(self,cfg):
        need(self.thread is None,'ALREADY_STARTED');self.thread=threading.Thread(target=self.run,args=(cfg,),name='employee-lifecycle');self.thread.start()
    def retire(self):
        self.dismiss.set()  # stop ingress before acknowledging the action
        if self.provider:self.provider.revoke()
        if self.pump:self.pump.stop.set()
    def run(self,cfg):
        c=self.control;seat=None
        try:
            from career_seat import CareerSeat
            from free_chat import FreeProvider,FreeWeb,FreePump
            seat=CareerSeat();self.seat=seat
            with ExitStack() as stack:
                stack.callback(seat.close);seat.boot();c.change(stage='WSL 已连接，正在核对配置与安装包');review=live.call(seat,op='review',config=cfg)
                seals={k:review[k] for k in ('base','live','profile')};need(all(isinstance(v,str) and onboard.HEX.fullmatch(v) for v in seals.values()),'REVIEW_INVALID');live.exclusive(self.out/'approval.json',dict(config=cfg,**seals))
                c.change(stage='正在所选 WSL 安装销售员工');s=live.call(seat,op='deploy',**seals);a=live.call(seat,op='audit');b=a['binding'];w=a['worker'];need(a['config']==cfg and all(a[k]==v for k,v in seals.items()) and a['display_name']==cfg['name'] and a['ssh_verified'] is True,'INSTALL_READBACK')
                need(s['online'] and w['online'] and s['device']==b['device']==w['device'] and b['heartbeat'] and b['employee']=='A-sales' and b['org']=='A' and not a['rows'],'START_BINDING')
                p=FreeProvider(ROOT,self.out/'requests.sqlite',cfg['capability']);self.provider=p;pump=FreePump(seat,p);self.pump=pump;t=threading.Thread(target=pump.run,name='member-model-relay',daemon=True);t.start()
                def stop_pump():
                    p.revoke();pump.stop.set();t.join(75);need(not t.is_alive(),'RELAY_STILL_ACTIVE')
                stack.callback(stop_pump);self.web=MemberGate(FreeWeb(seat,p),lambda:not self.dismiss.is_set() and not self.quit.is_set());stack.enter_context(member_web(self.web,self.port+1,self.hop))
                rooms=self.web.call(dict(op='native_web',action='rest',method='GET',target='/api/conversations',body=None))['data'];need(rooms.get('status')==200,'MEMBER_ROOMS_UNAVAILABLE');owner_rooms=[room['id'] for room in rooms['body'] if room.get('kind')=='direct' and set(room.get('members',[]))=={'A-backup','A-sales'}];need(len(owner_rooms)==1 and re.fullmatch(r'[\w-]{1,128}',owner_rooms[0],re.ASCII),'OWNER_ROOM_BINDING');self.dm_path='/api/conversations/'+owner_rooms[0]+'/messages'
                proof=dict(employee='A-sales',device=b['device'],profile=seals['profile'],display_name=a['display_name'],heartbeat=True,ssh_verified=True)
                live.exclusive(self.out/'installed.json',dict(config=cfg,proof=proof,base=a['base'],live=a['live']));c.change(phase='online',stage='已安装并接入 Cumora，可以自由对话',proof=proof,chat_url='/im/start');print('CAREER EMPLOYEE ONLINE',flush=True)
                nxt=time.monotonic()+15
                while not self.quit.is_set() and not self.dismiss.wait(.2):
                    need(not pump.error and seat.proc.poll() is None,'SEAT_STOPPED')
                    if time.monotonic()>=nxt:
                        current=live.call(seat,op='audit');need(current['worker']['online'] and current['binding']['device']==proof['device'],'EMPLOYEE_OFFLINE');nxt=time.monotonic()+15
                if self.dismiss.is_set():
                    self.perform_departure(pump,proof)
                    # Keep independent enterprise IM read-only until the local seat's normal expiry or operator stop.
                    while not self.quit.wait(.5):need(seat.proc.poll() is None,'IM_SEAT_EXPIRED')
        except Exception as exc:
            code=onboard.reason(exc);c.change(phase='error',chat_url=None,history_url=None,error=code,stage='未能完成本次操作，请查看错误码');print('CAREER SEAT ERROR',code,flush=True)
        finally:
            if getattr(seat,'cleaned',False):put(self.out/'cleanup.json',dict(cleaned=True,scope=seat.unit));print('CAREER TEST SCOPE CLOSED',flush=True)
    def perform_departure(self,pump,proof):
        seat=self.seat;c=self.control
        try:
            if self.mode!='start':
                a=live.call(seat,op='audit');rows=a['rows'];w=a['worker'];pairs=[]
                for q in (Q1,Q2):
                    originals=[r for r in rows if r['author']=='A-backup' and r['body']==q];need(len(originals)==1,'QUESTION_NOT_UNIQUE');orig=originals[0]['id'];answers=[r for r in rows if r['author']=='A-sales' and r['quote']==orig];need(len(answers)==1 and MARK in answers[0]['body'],'FOLLOWUP_NOT_GROUNDED');ans=answers[0];pairs.append(dict(origin=orig,reply=ans['id'],reply_sha256=live.sha(ans['body'].encode())))
                need(w['turns']==2 and not w['failures'] and len(rows)==4,'EMPLOYEE_TURN_COUNT');put(self.out/'chat-readback.json',dict(turns=pairs,events=pump.events,attempts=self.provider.attempts(),tool_calls=w['tool_calls']))
            req=dict(profile=proof['profile'],device=proof['device']);r=live.call(seat,op='offboard',**req);independent=live.call(seat,op='departure_audit');need(proof_matches(proof,r) and proof_matches(proof,independent),'DEPARTURE_UNVERIFIED');record={k:independent[k] for k in ('org','profile','employee','device',*CLEAN)}
            # Old tabs hit this same write gate. This refused probe never writes a native message.
            check=self.web.call(dict(op='native_web',action='rest',method='POST',target=self.dm_path,body={'body':'retired-check'}));need(check['data']['status']==410,'OLD_TAB_NOT_DISABLED')
            view=self.web.call(dict(op='native_web',action='rest',method='GET',target=self.dm_path,body=None))['data'];need(view.get('status')==200 and isinstance(view.get('body'),list),'DEPARTED_IM_READ')
            if self.mode!='start':
                byid={m['id']:m for m in view['body']};need(all(byid[item['reply']]['quotedMessageId']==item['origin'] and live.sha(byid[item['reply']]['body'].encode())==item['reply_sha256'] for item in pairs),'DEPARTED_IM_HISTORY_MISMATCH')
            live.exclusive(self.out/'departure-audit.json',independent)
            live.exclusive(self.out/'departure.json',record|{'old_tab_status':410,'native_member_history_status':view['status']});c.change(phase='departed',stage='已离职：Agent 和工作区已清理',proof=proof|{'heartbeat':False},chat_url=None,history_url='/im/history',departure=record);print('CAREER DEPARTURE VERIFIED',flush=True)
        except Exception as exc:
            # Fail closed: do not claim successful deletion, do not restore dispatch, do not destroy the IM tenant as a shortcut.
            code=onboard.reason(exc);c.change(phase='error',stage='离职清理未核实；已禁止新对话',error=code,chat_url=None,history_url=None);print('CAREER DEPARTURE ERROR',code,flush=True)
    def close(self):
        self.quit.set()
        if self.provider:self.provider.revoke()
        if self.thread:self.thread.join(300);need(not self.thread.is_alive(),'CLEANUP_PENDING')


def run_fixture(offline,original,out):
    """Test-only transport observer. Only verify two known benign texts; no original bodies logged."""
    sent=[];mutex=threading.Lock()
    def post(path,key,wire,*args):
        packet=json.loads(wire);msgs=packet['messages'];users=[m['content'] for m in msgs if m['role']=='user'];assistant=[m['content'] for m in msgs if m['role']=='assistant'];user=users[-1]
        with mutex:
            idx=len(sent);need(idx<2 and user==(Q1,Q2)[idx] and packet['model']==model._PIN,'ACCEPTANCE_SEND_SCOPE');need(idx==0 or (Q1 in users[:-1] and any(MARK in x for x in assistant if isinstance(x,str))),'ACCEPTANCE_CONTEXT_MISSING')
            if not offline:live.exclusive(HOME/f'external-turn-{idx+1}.json',dict(run=out.name,ordinal=idx+1))
            sent.append(dict(ordinal=idx+1,included_prior_pair=idx==1));put(out/'transport.json',dict(mode='fixture' if offline else 'external',sent=sent))
        if not offline:return original(path,key,wire,*args)
        return json.dumps({'model':model._PIN,'choices':[{'index':0,'message':{'role':'assistant','content':MARK},'finish_reason':'stop'}]}).encode()
    return post


def validate_run(d):
    load=lambda name:json.loads((d.out/name).read_bytes());w=load('browser.json');a=load('chat-readback.json');x=load('transport.json');r=load('departure.json');ins=load('installed.json');need(w['pass'] and w['offboard_posts']==1 and len(w['turns'])==2,'BROWSER_LIFECYCLE');need(all(all(u[k]==v[k] for k in ('origin','reply','reply_sha256')) for u,v in zip(w['turns'],a['turns'])),'IM_READBACK');need(a['events']==[dict(stage='accepted',reply_digest=row['reply_sha256']) for row in a['turns']] and a['attempts']==len(x['sent'])==2 and x['sent'][1]['included_prior_pair'],'MODEL_READBACK');need(proof_matches(ins['proof'],r) and d.control.state()['phase']=='departed','DEPARTURE_READBACK')
    live.exclusive(d.out/'pass.json',dict(mode=d.mode,external_calls=2 if d.mode=='paid-check' else 0,turns=a['turns'],offboard=r,capability=ins['config']['capability']));print('CAREER VERIFIED',d.mode,d.out.name,flush=True)

def main():
    ap=argparse.ArgumentParser();ap.add_argument('mode',choices=[*PORTS,'stop']);ap.add_argument('--open',action='store_true');args=ap.parse_args();mode=args.mode;need(os.name=='nt' and __debug__,'WINDOWS_REQUIRED');HOME.mkdir(parents=True,exist_ok=True);lease=HOME/'current.json'
    if mode=='stop':
        if lease.exists():put(HOME/('stop-'+json.loads(lease.read_bytes())['id']),dict(requested=True));print('Stop requested for career demo only.')
        return
    run=secrets.token_hex(8);out=HOME/run;out.mkdir();files=candidate();live.exclusive(out/'candidate.json',files);verified=HOME/'rehearsed.json'
    if mode!='rehearse':need(verified.is_file() and json.loads(verified.read_bytes())['candidate']==files,'REHEARSAL_REQUIRED');model._config(ROOT)
    if mode=='paid-check':need(os.getenv('WEYAI_AUTHORIZE_FREE_CHAT')=='1' and not (HOME/'external-turn-1.json').exists(),'PAID_CHECK_UNAUTHORIZED_OR_USED')
    live_web.COOKIE='weyai_career_'+str(PORTS[mode]);d=Deployment(out,mode,PORTS[mode]);need(d.control.available,'WSL_NOT_REGISTERED')
    with ExitStack() as stack:
        if mode!='start':
            from unittest.mock import patch
            if mode=='rehearse':stack.enter_context(patch.object(model,'_config',return_value=('/offline','local-fixture')))
            stack.enter_context(patch.object(model,'_post',new=run_fixture(mode=='rehearse',model._post,out)))
        stack.callback(d.close);url=stack.enter_context(admin(d));print('CAREER LISTENING',url,flush=True)
        subprocess.run(['node',str(HERE/'career_browser.mjs'),'ready' if mode=='start' else mode,str(out)],cwd=ROOT,check=True,timeout=480)
        if mode=='start':
            need(d.control.state()['phase']=='draft' and d.thread is None and json.loads((out/'browser.json').read_bytes())['pass'],'NOT_DRAFT');live.exclusive(lease,dict(id=run));print('CAREER ADMIN READY',url,flush=True)
            try:
                if args.open:webbrowser.open(url)
                while not (HOME/('stop-'+run)).exists():time.sleep(.5)
            except KeyboardInterrupt:pass
            finally:
                if lease.exists() and json.loads(lease.read_bytes())['id']==run:lease.unlink()
        else:validate_run(d)
    if mode=='rehearse':need(json.loads((out/'cleanup.json').read_bytes())['cleaned'],'SCOPE_REMAINS');put(verified,dict(run=run,candidate=files))

if __name__=='__main__':
    try:main()
    except Exception as exc:print('CAREER STOPPED',onboard.reason(exc),flush=True);sys.exit(2)
