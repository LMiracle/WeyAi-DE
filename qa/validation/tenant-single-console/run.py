"""Windows single-control-process acceptance; owns only fresh QA resources."""
from contextlib import closing
import hashlib
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
from queue import Queue, Empty
import re
import secrets
import shutil
import socket
import sqlite3
import subprocess as sp
import sys
import tempfile
from threading import Lock, Thread
import time
import traceback

HERE=Path(__file__).resolve().parent
QA,ROOT=HERE.parent,HERE.parents[2]
sys.path[:0]=[str(QA/'tenant-windows-chat'),str(ROOT/'de-server/tenant'),str(QA/'release-web')]
_prior_spec=spec_from_file_location('_prior_windows_chat',QA/'tenant-windows-chat'/'run.py')
_prior=module_from_spec(_prior_spec)
_prior_spec.loader.exec_module(_prior)
OWNER=_prior.OWNER
USER,EMPLOYEE,WORKSPACE,ACTOR,HOST=_prior.USER,_prior.EMPLOYEE,_prior.WORKSPACE,_prior.ACTOR,_prior.HOST
SOURCES,profile,files,stat_wsl,safe,need=_prior.SOURCES,_prior.profile,_prior.files,_prior.stat_wsl,_prior.safe,_prior.need
from employees import Employees
from runtime_gate import RuntimeGate
from seat_fixture import WSL_ENV, _check_cleanup
from store import Problem
from tenant_delivery import Delivery, WslTarget
from windows_ui import serve

LIMIT=8192


def exact_replace(s,old,new):
    need(s.count(old)==1,'PINNED_FIXTURE_TEMPLATE')
    return s.replace(old,new,1)


def shell(base,nonce,member=False):
    need(re.fullmatch(r'/tmp/weyde-profile-[A-Za-z0-9]{10}',base) and re.fullmatch('[a-f0-9]{16}',nonce),'NAMESPACE_INPUT')
    s=(QA/'a02-web/namespace.sh').read_text(encoding='utf8')
    anchor='mount -t tmpfs -o noswap,size=1536m,nodev,nosuid,mode=1777 tmpfs /tmp'
    s=exact_replace(s,anchor,f'''exec 9< {base}
{anchor}
install -d -m700 /tmp/windows-profile-import
mount --bind /proc/1/fd/9 /tmp/windows-profile-import
exec 9<&-''')
    return exact_replace(s,'qa/validation/a02-web/scenario.py "$1"',
                         f'qa/validation/tenant-single-console/private_seat.py "$1" {nonce} {"member-web" if member else "private"} <&8').encode()


class Private:
    def __init__(self,root,unit,script,record,*,lifetime=285):
        need(type(lifetime) is int and 120<=lifetime<=1800,'SCOPE_LIFETIME')
        self.record=record
        self.queue=Queue(1)
        self.lock=Lock()
        self.broken=False
        self.stderr=[]
        args=root+['/usr/bin/systemd-run','--quiet','--scope','--unit='+unit,
                   '--property=MemorySwapMax=0',f'--property=RuntimeMaxSec={lifetime}s','--property=TimeoutStopSec=5s','--',
                   '/usr/bin/unshare','--mount','--uts','--pid','--fork','--kill-child','--ipc','--net','--mount-proc',
                   '--','/bin/bash','-c','exec 8<&0; exec /bin/bash -c "$1" -- "$2"','--',script.decode(),'accept']
        self.proc=sp.Popen(args,cwd=ROOT,stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.PIPE)
        self.reader=Thread(target=self._pump,daemon=True)
        self.err_reader=Thread(target=self._errors,daemon=True)
        self.reader.start();self.err_reader.start()

    def _errors(self):
        for raw in self.proc.stderr:
            s=raw.decode(errors='replace').strip()
            if re.fullmatch(r'a02-namespace line=\d+ exit=\d+|mount: /tmp/windows-profile-import: [A-Za-z .]+',s):self.stderr.append(s)

    def _pump(self):
        try:
            for raw in self.proc.stdout:
                need(len(raw)<=getattr(self,'output_limit',32768),'PRIVATE_OUTPUT_SIZE')
                s=raw.decode().strip()
                if re.fullmatch(r'@namespace mnt:\[\d+\]',s):self.record['mount_namespace']=s.split()[1]
                elif re.fullmatch(r'@phase [a-z_]{1,60}',s):self.record['private_phases'].append(s.split()[1])
                elif s.startswith(('@rpc ','@observation ','@result ','@error ')):
                    tag,data=s.split(' ',1); data=json.loads(data)
                    if tag=='@rpc':self.queue.put_nowait(data)
                    elif tag=='@observation':self.record['private'].update(data)
                    else:self.record['private_'+tag[1:]]=data
        except Exception as e:
            self.record['private_read_error']=safe(e)
        finally:
            try:self.queue.put_nowait(None)
            except Exception:pass

    def receive(self,timeout):
        try:r=self.queue.get(timeout=timeout)
        except Empty:
            self.broken=True
            raise Problem(503,'PRIVATE_FRAME_TIMEOUT') from None
        if r is None:
            self.broken=True
            raise Problem(503,'PRIVATE_FRAME_EOF')
        if set(r)=={'error'}:
            code=r['error']['code']
            need(re.fullmatch('[A-Z_]{1,60}',code),'PRIVATE_ERROR_CODE')
            raise Problem(r['error']['status'],code)
        need(set(r)=={'ok'} and isinstance(r['ok'],dict),'PRIVATE_RESPONSE')
        return r['ok']

    def request(self,data,timeout=48):
        wire=json.dumps(data,ensure_ascii=True,separators=(',',':')).encode()+b'\n'
        need(len(wire)<=LIMIT,'PRIVATE_FRAME_SIZE')
        with self.lock:
            if self.broken or self.proc.poll() is not None:raise Problem(503,'PRIVATE_CONNECTION_CLOSED')
            try:
                self.proc.stdin.write(wire);self.proc.stdin.flush()
            except OSError:
                self.broken=True
                raise Problem(503,'PRIVATE_CONNECTION_CLOSED') from None
            return self.receive(timeout)

    def close(self):
        try:
            if not self.broken and self.proc.poll() is None:
                need(self.request({'op':'finish'},5)=={'finished':True},'PRIVATE_FINISH')
        finally:
            self.proc.stdin.close()
            try:self.record['private_exit']=self.proc.wait(30)
            except sp.TimeoutExpired:
                self.proc.kill();self.record['private_exit']=self.proc.wait(5)
            self.reader.join(5);self.err_reader.join(5)
            need(not self.reader.is_alive() and not self.err_reader.is_alive(),'PRIVATE_PIPE_DRAIN')
            if self.stderr:self.record['private_stderr']=self.stderr


class SeatTransport(WslTarget):
    """WslTarget's actual non-root apply/inspect; only socket-bound ops use QA stdio."""
    def __init__(self,user,base,peer,org,record):
        super().__init__(user,base=base)
        self.peer,self.org,self.record=peer,org,record
        self.pin=None
        self.binding=None
        self.calls=[]
        self.direct_view=None

    def call(self,op,target,revision,digest,**fields):
        need(target['tenant']==self.org and target['employee']==EMPLOYEE and target['workspace']==WORKSPACE
             and target['host']==HOST and revision==1 and re.fullmatch('[a-f0-9]{64}',digest),'WINDOWS_EXACT_SEAT')
        entry=dict(op=op,digest=digest,route='private receiver stdio' if op in ('activate','presence') else 'WslTarget')
        if op in ('activate','presence'):
            need((target,revision,digest)==self.binding,'WINDOWS_APPROVAL_BINDING')
            if op=='activate':
                need(not any(c['op']=='activate' for c in self.calls),'WINDOWS_DUPLICATE_START')
                # Fixed sender path; verify no socket visible before replacing its transport.
                key=__import__('hashlib').sha256(json.dumps([self.org,EMPLOYEE],separators=(',',':')).encode()).hexdigest()
                sock='/run/weyai-de/activate/'+key+'.sock'
                p=sp.run(self.direct_view+['/usr/bin/test','!','-S',sock],capture_output=True,timeout=10)
                need(p.returncode==0,'WINDOWS_FIXED_SOCKET_UNEXPECTED')
                self.record['windows_fixed_socket']={'path':sock,'visible_from_wsl_target':False,'test_exit':p.returncode}
                entry['request_id']=fields['ticket']['request_id']
            self.calls.append(entry)
            result=self.peer.request(dict(op=op,target=target,revision=revision,digest=digest,**fields))
        else:
            need(op in ('authorize','apply','inspect'),'WINDOWS_RECEIVER_OPERATION')
            need(self.binding is None if op=='authorize' else (target,revision,digest)==self.binding,'WINDOWS_APPROVAL_BINDING')
            if op=='apply':
                need(not any(c['op']=='apply' for c in self.calls),'WINDOWS_DUPLICATE_INSTALL')
                entry['signed']=bool(re.fullmatch('[a-f0-9]{128}',fields['signature']))
            self.calls.append(entry)
            result=super().call(op,target,revision,digest,**fields)
        entry['ack']=True
        return result


def read_control(store):
    with closing(sqlite3.connect(store.path.as_uri()+'?mode=ro',uri=True)) as db:
        need(db.execute('PRAGMA integrity_check').fetchone()==('ok',),'CONTROL_SQL_INTEGRITY')
        def get(sql):return [list(r) for r in db.execute(sql)]
        jobs=get('SELECT org,employee,rev,sha,state,observed FROM profile_jobs')
        for row in jobs:
            if row[-1]:row[-1]=json.loads(row[-1])
        return dict(jobs=jobs,starts=get('SELECT org,employee,digest,actor,request_id,state FROM runtime_starts'),
                    entries=get('SELECT org,employee,digest,computer,room,origin FROM runtime_entries'),
                    frozen=get('SELECT org,id,rev,sha FROM candidates'))


def stage_browser(path):
    prior=(QA/'tenant-windows-chat/windows_browser.mjs').read_text(encoding='utf8')
    prefix,mark,rest=prior.partition("  await click('#reloadDelivery');")
    need(bool(mark),'BROWSER_TEMPLATE')
    extension=(HERE/'browser.mjs').read_text(encoding='utf8')
    prefix=exact_replace(prefix,"const writes=['/api/session',route,route+'/freeze',route+'/deploy'];",
        "const writes=['/api/session',route,route+'/freeze',route+'/onboard'];")
    prefix=exact_replace(prefix,"const pending=new Map(),lookup=new Map();", "const pending=new Map(),lookup=new Map(),raws=new Map();\nlet canNavigate=false,navSid,adminTarget,navTarget;\nconst im=f.im, nav={};")
    prefix=exact_replace(prefix,"pending.delete(i);no(Error('CDP_TIMEOUT'))", "pending.delete(i);if(method!=='Browser.close')out.cdp_timeout_method=method;no(Error('CDP_TIMEOUT'))")
    prefix=exact_replace(prefix,"const me=await command('Browser.getVersion',{},null);", "const me=await command('Browser.getVersion',{},null,18000);")
    prefix=exact_replace(prefix,"{stdio:['ignore','ignore','ignore','pipe','pipe'],windowsHide:true});", "{stdio:['ignore','ignore','pipe','pipe','pipe'],windowsHide:true});\nconst chromeDiagnostics=[];\nchild.stderr.setEncoding('utf8').on('data', raw=>{for(const line of raw.split('\\n')){const m=line.match(/\\[(?:[0-9.:]+:)?(?:ERROR|WARNING):([a-zA-Z0-9_./-]+):([0-9]+)\\]/);if(m&&chromeDiagnostics.length<15)chromeDiagnostics.push(m[1].split('/').pop()+':'+m[2]);}});")
    prefix=exact_replace(prefix,"const out={stage:'chrome_launch',posts:[],http:{},denied:0,dialogs:0};", "const out={stage:'chrome_launch',posts:[],http:{},denied:0,dialogs:0,chromeDiagnostics};")
    prefix=exact_replace(prefix,"      let permit=u.origin===f.origin && ['GET','HEAD'].includes(q.method);", """      let permit=u.origin===f.origin && ['GET','HEAD'].includes(q.method)
        && (!u.pathname.startsWith(route+'/chat/')||canNavigate);
      if(canNavigate && u.origin===im && ['GET','HEAD'].includes(q.method))permit=true;
      if(canNavigate && f.member_cookie && u.origin===im && q.method==='POST'){
        const room='/api/conversations/'+f.room;
        if(u.pathname==='/api/auth/ws-ticket'||[room+'/read',room+'/typing'].includes(u.pathname))permit=true;
        if(nav.armed && u.pathname===room+'/messages' && !out.message_posts){let b;try{b=JSON.parse(q.postData)}catch{};if(b?.body==='请用一句话确认已收到租户岗位测试。' && !b.quotedMessageId){permit=true;out.message_posts=1;}}
      }
      const validBody=u.pathname!==route+'/onboard'||q.postData===JSON.stringify({digest:out.digest});""")
    prefix=exact_replace(prefix,"if(u.origin===f.origin && q.method==='POST' && u.pathname===next)", "if(u.origin===f.origin && q.method==='POST' && u.pathname===next && validBody)")
    prefix=exact_replace(prefix,"`--proxy-bypass-list=<-loopback>;${host}`", "`--proxy-bypass-list=<-loopback>;${host};${new URL(f.im).host}`")
    prefix=exact_replace(prefix,"p.message.includes(f.profile.host)","[f.profile.host,f.profile.name,f.profile.owner,'1'].every(x=>p.message.includes(x))")
    prefix=exact_replace(prefix,"try{return JSON.parse(await fs.readFile(path.join(f.temp,'approval.json'),'utf8')).digest===digest}catch{return false}",
        "if(await fs.stat(path.join(f.temp,'operator_error')).catch(()=>null))throw Error('OPERATOR_ERROR');try{return JSON.parse(await fs.readFile(path.join(f.temp,'approval.json'),'utf8')).digest===digest}catch{return false}")
    prefix=exact_replace(prefix,"    if(method==='Page.javascriptDialogOpening'){", "    observe(method,p,m.sessionId);\n    if(method==='Page.javascriptDialogOpening'){")
    prefix=exact_replace(prefix,"requestId:p.requestId,...(permit?{}:{errorReason:'BlockedByClient'})}).catch", "requestId:p.requestId,...(permit?{}:{errorReason:'BlockedByClient'})},m.sessionId).catch")
    prefix=exact_replace(prefix,"  sid=(await command('Target.attachToTarget'", "  adminTarget=targetId;\n  sid=(await command('Target.attachToTarget'")
    prefix=exact_replace(prefix,"${el('#deploy')}.disabled && ${el('#imChat')}.hidden", "${el('#onboard')}.disabled && ${el('#imChat')}.hidden")
    # observer declarations must precede the prior driver's try / first CDP event.
    cut=prefix.index('try{\n  const me=')
    definitions,_,actions=extension.partition('// BEGIN ACTIONS\n')
    need(bool(actions),'BROWSER_EXTENSION')
    path.write_text(prefix[:cut]+definitions+'\n'+prefix[cut:]+actions,encoding='utf8')


def browser(store,delivery,seat,org,p,setup,peer,tmp,proof,user,entry=None):
    from urllib.parse import urlsplit
    runtime=RuntimeGate(delivery)
    scratch=tmp/'chrome';scratch.mkdir()
    driver=tmp/'windows_browser.mjs';stage_browser(driver)
    stop=False
    from threading import Event
    done=Event(); observer={}
    private_origin=f'http://127.0.0.1:{setup["port"]}'
    im=entry.origin if entry else private_origin
    need(re.fullmatch('[A-Za-z0-9_.-]{1,80}',setup['computer']) and re.fullmatch('[A-Za-z0-9_.-]{1,80}',setup['room'])
         and type(setup['port']) is int and 0<setup['port']<65536,'NATIVE_SETUP')
    def authorize():
        try:
            while not done.wait(.08):
                flag=scratch/'frozen.json'
                if not flag.is_file():continue
                try: pin=json.loads(flag.read_bytes())['digest']
                except (ValueError, KeyError):continue
                need(re.fullmatch('[a-f0-9]{64}',pin),'FREEZE_PIN')
                state=read_control(store)
                need(state==dict(jobs=[],starts=[],entries=[],frozen=[[org,EMPLOYEE,1,pin]]),'PRE_APPROVAL_SQL')
                config=json.loads(store.candidate(ACTOR,org,EMPLOYEE,pin))
                need(config['profile']==p and config['revision']==1 and config['workspace']==WORKSPACE,'FROZEN_PROFILE')
                approval=delivery.authorize(ACTOR,org,EMPLOYEE,pin)
                seat.binding=(approval['target'],approval['revision'],approval['authorized'])
                seat.pin=pin
                need(peer.request({'op':'bind','approval':approval})=={'bound':True},'PRIVATE_BIND')
                runtime.prepare(ACTOR,org,EMPLOYEE,pin,setup['computer'],setup['room'],private_origin+'/')
                if entry:
                    need(im!=private_origin,'MEMBER_ORIGIN_NOT_SEPARATE')
                    runtime.change_member_origin(ACTOR,org,EMPLOYEE,pin,setup['computer'],setup['room'],private_origin,im)
                before=read_control(store)
                need(before['jobs']==[[org,EMPLOYEE,1,pin,'authorized',None]] and before['starts']==[] and
                     before['entries']==[[org,EMPLOYEE,pin,setup['computer'],setup['room'],im+'/']],'PREINSTALL_TRUSTED_PREPARE')
                proof.update(pre_approval=state,pre_onboard=before,approval=approval)
                (scratch/'approval.json').write_text(json.dumps({'digest':pin}),encoding='utf8')
                return
        except Exception as exc:
            observer['code']=safe(exc)
            observer['sites']=[f'{Path(x.filename).name}:{x.lineno}' for x in traceback.extract_tb(exc.__traceback__)[-5:]]
            (scratch/'operator_error').touch()
    with serve(store,ACTOR,delivery) as (origin,grant):
        proof['http']=dict(pid=os.getpid(),origin=origin,sqlite=store.path.name)
        need(urlsplit(origin).port!=setup['port'],'PORT_COLLISION')
        with socket.socket() as s:
            need(s.connect_ex(('127.0.0.1',setup['port']))!=0,'NATIVE_ORIGIN_ALREADY_LISTENING_IN_WINDOWS')
        thread=Thread(target=authorize,daemon=True);thread.start()
        try:
            r=sp.run([shutil.which('node'),str(driver)],input=json.dumps(dict(origin=origin,grant=grant,temp=str(scratch),
                actor=ACTOR,org=org,emp=EMPLOYEE,workspace=WORKSPACE,profile=p,im=im,computer=setup['computer'],room=setup['room'],member_cookie=entry.cookie if entry else None)).encode(),
                capture_output=True,timeout=145,cwd=ROOT)
            proof['browser_exit']=r.returncode
            if observer:proof['operator_error']=observer
            need(0<len(r.stdout)<16000,'WINDOWS_BROWSER_OUTPUT')
            proof['browser']=json.loads(r.stdout)
            proof['control_sql']=read_control(store)
            if seat.pin is not None and any(c['op']=='apply' and c.get('ack') for c in seat.calls):
                t,rev,pin=seat.binding
                proof['independent_inspect']=seat.call('inspect',t,rev,pin)
                key=__import__('hashlib').sha256(json.dumps([org,EMPLOYEE],separators=(',',':')).encode()).hexdigest()
                slot=seat.base+'/'+key
                proof['install_inode']={'base':stat_wsl(user,seat.base),'slot':stat_wsl(user,slot),
                                        'config':stat_wsl(user,slot+'/'+pin+'/onboarding-config.json')}
        finally:
            done.set();thread.join(52)
            need(not thread.is_alive(),'OPERATOR_THREAD_STOP')


def reconcile(e):
    w=e.get('windows',{}); obs=e.get('private',{}); b=w.get('browser',{}); sql=w.get('control_sql',{}); a=w.get('approval',{})
    if not (a and b and b.get('onboard_status')==202 and w.get('independent_inspect') and obs.get('native')):return
    t=a['target']; org=t['tenant']; pin=a['authorized']; native=obs['native']; ready=obs.get('ready'); c=native['computer']; r=native['room']
    calls=w['transport_calls']; start=[x for x in calls if x['op']=='activate']; installs=[x for x in calls if x['op']=='apply']
    rp=f'/api/tenants/{org}/employees/{EMPLOYEE}'
    need(len(start)==len(installs)==1 and start[0]['ack'] and installs[0]['signed'] and installs[0]['ack'],'SINGLE_SIGNED_INSTALL_AND_START')
    need([x['op'] for x in calls[:4]]==['authorize','apply','inspect','activate'] and
         [x['op'] for x in obs['receiver_calls'][:2]]==['inspect','activate'] and
         obs['receiver_calls'][1]['request_id']==start[0]['request_id'],'INSTALL_BEFORE_START')
    need(sql['jobs']==[[org,EMPLOYEE,1,pin,'config_installed',w['independent_inspect']]] and
         sql['frozen']==[[org,EMPLOYEE,1,pin]] and
         sql['starts']==[[org,EMPLOYEE,pin,ACTOR,start[0]['request_id'],b['onboard']['state']]] and
         sql['entries']==[[org,EMPLOYEE,pin,c,r,b['im_origin']+'/']],'CONTROL_DB_JOIN')
    need(obs['private_install_readback']==w['independent_inspect'] and
         all(obs['strict_broker_inode_view'][x]==y for x,y in w['install_inode'].items()),'INSTALL_INODE_JOIN')
    need(b['posts']==['/api/session',rp,rp+'/freeze',rp+'/onboard'] and b['dialogs']==1 and b['same_cookie'] and
         b['draft_reload'] and b['initial_link_hidden'] and b['onboard']==dict(digest=pin,state=b['onboard']['state']) and
         b['http'][rp+'/onboard']==202,'ONE_CONSOLE_COOKIE')
    e['verified']['one_console_onboard']=True
    if ready:
        need(ready==dict(im_online=True,heartbeat=True,tenant=org,workspace=WORKSPACE,employee=EMPLOYEE,
                         room=r,computer=c,revision=1,digest=pin) and
             native['heartbeats']>=1 and native['final']['last_seen']>native['initial']['last_seen'] and
             native['final']['computer']==c and native['final']['employee']==EMPLOYEE and native['final']['workspace']==WORKSPACE and
             obs['worker']['config']==w['install_inode']['config'] and obs['worker']['readonly'] and obs['worker']['digest']==pin,
             'NATIVE_HEARTBEAT_JOIN')
        e['verified']['strict_launcher_heartbeat']=True
        if b.get('online_device')==c and b.get('chat_path')==rp+'/chat/'+pin and b.get('redirect_http')==303 and b.get('redirect_location')==b['im_origin']+'/':
            e['verified']['official_entry']=True
    if e.get('member_mode'):
        if b.get('stage')!='done':return
        origin,reply=b['message_id'],b['reply_id']
        need(bool(re.fullmatch(r'm-[A-Za-z0-9_-]+',origin)) and origin!=reply and b['message_posts']==1 and b['member_id']=='A-backup' and b['quote_visible'] and b['native_navigation']['http']==200 and w['browser_exit']==0,'MEMBER_UI')
        need(native['sql']==native['member']==[dict(id=origin,room=r,author='A-backup',body='请用一句话确认已收到租户岗位测试。',quote=None),dict(id=reply,room=r,author=EMPLOYEE,body='已收到租户岗位测试。',quote=origin)],'NATIVE_QUOTED_PAIR')
        need(obs['worker_sql']==dict(claims=[[origin]],anchor=[[reply]]) and obs['model']==dict(kind='scripted loopback',requests=1,accepted=1,external_calls=0,paid_calls=0),'WORKER_CLAIM_AND_MODEL')
        entry=e['member_entry'];need(entry['anonymous_denied'] and entry['closed'] and entry['host']=='127.0.0.1' and b['im_origin']==f"http://127.0.0.1:{entry['port']}" and entry['index_sha256']==native['asset_sha256']['index.html'],'REAL_MEMBER_ENTRY')
        need(b['native_assets']['index.html']==entry['index_sha256'] and any(k.endswith('.js') for k in b['native_assets']) and any(k.endswith('.css') for k in b['native_assets']) and all(native['asset_sha256'].get(k)==v for k,v in b['native_assets'].items()),'NATIVE_ASSET_JOIN')
        e['verified']['native_quoted_chat']=True
        return
    # Leave formal chat unpassed rather than substituting API messages, a second
    # browser/admin session, relay credentials or a synthesized employee answer.
    need(b.get('message_posts',0)==0 and native['sql']==native['member']==[] and
         obs['model']['requests']==0 and obs.get('worker_sql',dict(claims=[],anchor=[]))==dict(claims=[],anchor=[]),'NO_CHAT_SUBSTITUTION')
    e['verified']['no_native_write_or_model_request']=True


def main(member=False):
    need(os.name=='nt' and sys.dont_write_bytecode and __debug__,'WINDOWS_PYTHON_B_REQUIRED')
    nonce=secrets.token_hex(8)
    dest=HERE/'evidence'/nonce;dest.mkdir(parents=True)
    print(dest.relative_to(ROOT).as_posix(),flush=True)
    source_paths={ROOT/'demo/live_web.py',ROOT/'demo/live_web_inner.py',*SOURCES,*HERE.glob('*.py'),*HERE.glob('*.mjs'),*(QA/'tenant-windows-chat').glob('*.py'),*(QA/'tenant-windows-chat').glob('*.mjs')}
    rec=dict(nonce=nonce,member_mode=member,full_pass=False,exit=2,first_unpassed='admission',source_sha256=files(source_paths),
             windows={},private={},private_phases=[],cleanup={},verified={})
    org='windows-chat-'+nonce; unit=f'weyai-tenant-runtime-{nonce}.scope'
    binary=str(Path(os.environ['SystemRoot'])/'System32/wsl.exe')
    user=[binary,'-d','Ubuntu-22.04','-u',USER,'--cd','/','--exec']
    root=[binary,'-d','Ubuntu-22.04','-u','root','--cd',str(ROOT),'--exec',*WSL_ENV]
    base=peer=None
    try:
        need(shutil.which('node') and Path('C:/Program Files/Google/Chrome/Application/chrome.exe').is_file(),'WINDOWS_CHROME_NODE_REQUIRED')
        need(hasattr(RuntimeGate,'prepare') and "id=\"onboard\"" in (ROOT/'de-server/tenant/index.html').read_text(encoding='utf8'), 'PRODUCT_ONBOARD_NOT_READY')
        need(sp.check_output(user+['/usr/bin/id','-u'],timeout=10).strip()==b'65534','WSL_SYSTEM_UID')
        base=sp.check_output(user+['/usr/bin/mktemp','-d','/tmp/weyde-profile-XXXXXXXXXX'],timeout=10).decode().strip()
        rec['first_unpassed']='private_native_start'
        with tempfile.TemporaryDirectory(dir=HERE,prefix='private-'+nonce+'-') as tmp:
            tmp=Path(tmp)
            try:
                peer=Private(root,unit,shell(base,nonce,member),rec)
                setup=peer.receive(95)
                need(set(setup)=={'computer','room','port'},'PRIVATE_SETUP')
                p=profile(nonce)
                store=Employees(tmp/'control.sqlite')
                store.provision(org,'Windows Single Console QA',WORKSPACE,ACTOR)
                store.resource(org,'owner',OWNER,'QA ordinary member')
                store.resource(org,'host',HOST,'QA WSL seat')
                seat=SeatTransport(USER,base,peer,org,rec['windows']);seat.direct_view=user
                rec['windows']['transport_calls']=seat.calls
                delivery=Delivery(store,seat)
                rec['first_unpassed']='windows_console'
                if member:
                    from member_entry import entry
                    rec['member_entry']={}
                    with entry(peer,rec['member_entry']) as web:
                        browser(store,delivery,seat,org,p,setup,peer,tmp,rec['windows'],user,web)
                else:browser(store,delivery,seat,org,p,setup,peer,tmp,rec['windows'],user)
                rec['first_unpassed']=rec['windows']['browser']['stage']
            finally:
                if peer:peer.close()
        reconcile(rec)
    except (Exception,KeyboardInterrupt) as exc:
        rec['exception']=dict(code=safe(exc),sites=[f'{Path(x.filename).name}:{x.lineno}' for x in traceback.extract_tb(exc.__traceback__)[-8:]])
    finally:
        if peer:
            try:
                _check_cleanup(root,unit,rec.get('mount_namespace'));rec['cleanup']['scope_verified']=True
            except Exception as exc:rec['cleanup']['scope_error']=safe(exc)
        if base and re.fullmatch(r'/tmp/weyde-profile-[A-Za-z0-9]{10}',base):
            try:
                sp.run(user+['/bin/rm','-rf','--',base],check=True,timeout=15)
                rec['cleanup']['wsl_install_absent']=sp.run(user+['/usr/bin/test','!','-e',base],timeout=10).returncode==0
            except Exception as exc:rec['cleanup']['install_error']=safe(exc)
        if 'tmp' in locals():rec['cleanup']['windows_temp_absent']=not tmp.exists()
        rec['source_unchanged']=files(source_paths)==rec['source_sha256']
        if (member and rec['verified'].get('native_quoted_chat') and rec['verified'].get('strict_launcher_heartbeat') and rec['verified'].get('official_entry') and rec['source_unchanged'] and rec.get('private_exit')==0 and rec['private'].get('worker_gone') and rec['windows']['browser'].get('profile_removed') and all(rec['cleanup'].get(k) is True for k in ('scope_verified','wsl_install_absent','windows_temp_absent')) and 'exception' not in rec):
            rec.update(first_unpassed=None,exit=0,full_pass=True)
        (dest/'receipt.json').write_text(json.dumps(rec,indent=2,ensure_ascii=False)+'\n',encoding='utf8')
    print(json.dumps({k:rec[k] for k in ('exit','full_pass','first_unpassed','verified','cleanup')} | {'error':rec.get('exception')}),flush=True)
    return rec['exit']


if __name__=='__main__':
    need(sys.argv[1:] in ([],['--member-web']),'ARGUMENTS')
    sys.exit(main(bool(sys.argv[1:])))
