"""Real pinned Cumora, same employee process across two parent-controlled barriers."""
import copy, ctypes, hashlib, json, os, queue, re, secrets, subprocess, sys, threading
from contextlib import contextmanager
from pathlib import Path
H=Path(__file__).resolve().parent;ROOT=H.parents[3]
TOTAL='本周销售230元，退款30元，净额200元。';REGIONS='华东：销售150元，退款20元，净额130元；华南：销售80元，退款10元，净额70元。'
METRIC=r'销售 *-?[0-9]{1,12} *元，退款 *-?[0-9]{1,12} *元，净额 *-?[0-9]{1,12} *元'
def answer_ok(who,text):
    if type(text) is not str or len(text)>300:return False
    if who=='A-requester':return bool(re.fullmatch('本周'+METRIC+'。',text))
    if who=='A-peer':return any(re.fullmatch(a+'：'+METRIC+'；'+b+'：'+METRIC+'。',text) for a,b in [('华东','华南'),('华南','华东')])
    return False

def need(b,code):
    if not b:raise ValueError(code)

def save_new(name,obj):
    d=H/'evidence';d.mkdir(exist_ok=True);p=d/name
    raw=(json.dumps(obj,ensure_ascii=False,indent=2)+'\n').encode('utf8')
    with p.open('xb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
    return {'path':p.relative_to(ROOT).as_posix(),'sha256':hashlib.sha256(raw).hexdigest()}

class _Chat:
    def __init__(self,p,q,nonce,pick):self.proc=p;self.q=q;self.nonce=nonce;self.pick=pick;self.stage='start'
    def line(self,secs):
        try:b=self.q.get(timeout=secs)
        except queue.Empty:raise ValueError('im_timeout') from None
        need(b and len(b)<=65536 and b.endswith(b'\n'),'im_eof_or_oversize');s=b.decode('utf8').strip()
        if re.fullmatch('@failed_[a-z_]+',s):raise ValueError(s)
        return s
    def event(self,tag,seconds=90):
        x=json.loads(self.line(seconds));need(isinstance(x,dict),'im_event')
        if x.get('event')=='failure' and re.fullmatch('[a-zA-Z0-9_]{1,75}',x.get('code','')):raise ValueError(x['code'])
        need(x.get('event')==tag,'im_phase');return x
    def send(self,cmd):
        self.proc.stdin.write((json.dumps(cmd,ensure_ascii=True)+'\n').encode('ascii'));self.proc.stdin.flush()
    def ambiguous(self):
        need(self.stage=='start','wrong_phase');self.stage='busy';need(self.line(45)=='@isolated','namespace_setup');need(re.fullmatch(r'cache_blobs=\d+ npm=246 deb=4',self.line(240)),'offline_integrity')
        m=self.event('mid',150);need(m['namespace']=='ns-'+self.nonce and m['sqlVerified'] is True and m['viewsVerified'] is True and m['decision']=='clarify' and m['pendingCount']==2,'mid_invalid');need(m['sql']['originEmployeeReplies']=={'A-requester':0,'A-peer':0},'premature_reply')
        self.mid=m;self.witness=save_new(self.nonce+'-midpoint.json',m);self.stage='mid';return copy.deepcopy(dict(m,midpointReceipt=self.witness))
    def confirm(self):
        need(self.stage=='mid','wrong_phase');self.stage='busy';self.send(dict(op='confirm',pick=self.pick));self.chosen=self.event('confirmed');d=self.chosen
        need(d['action']=='resume' and d['pendingCount']==1 and d['sqlVerified'] is True and d['replay']['action']=='ignore','bad_resume');pairs=[(o,q) for o,q in zip(self.mid['origins'],self.mid['questions']) if (o['conversation'],o['message_id'],o['author'],q)==(d['originDm'],d['originId'],d['requesterId'],d['questionId'])];need(len(pairs)==1,'unbound_resume');self.stage='confirmed';return copy.deepcopy(d)
    def finish(self,chosen,answer):
        need(self.stage=='confirmed' and chosen==self.chosen,'wrong_decision');need(answer_ok(self.chosen['requesterId'],answer),'invalid_answer_format');self.stage='busy';self.send(dict(op='finish',text=answer));self.proc.stdin.close();f=self.event('final')
        need(f['namespace']==self.mid['namespace'] and f['sqlVerified'] is True and f['viewsVerified'] is True and f['origins']==self.mid['origins'] and f['questions']==self.mid['questions'] and f['resume']=={k:self.chosen[k] for k in ('action','originDm','originId','requesterId','questionId','decisionId')} and f['midpointSqlAt']==self.mid['sql']['at'],'unbound_final')
        view=next(v for v in f['views'].values() if v['conversation']==self.chosen['originDm']);got=next(r for r in view['rows'] if r['id']==f['finalReplyId']);need(got==dict(id=f['finalReplyId'],quote=self.chosen['originId'],text=answer,author='A-sales'),'final_text');need(self.proc.wait(timeout=30)==0,'namespace_exit');self.stage='done';return dict(f,midpointReceipt=dict(self.witness))

@contextmanager
def chat(pick):
    need(type(pick) is int and pick in (0,1),'bad_pick');need(sys.platform=='win32','requires_windows_wsl');b=ctypes.create_unicode_buffer(32768);n=ctypes.windll.kernel32.GetSystemDirectoryW(b,len(b));need(0<n<len(b),'system_directory');system=Path(b.value);nonce=secrets.token_hex(8);mount=H/('ns-'+nonce);mount.mkdir();p=None
    try:
        argv=[str(system/'wsl.exe'),'-d','Ubuntu-22.04','--exec','/usr/bin/env','-i','PATH=/usr/sbin:/usr/bin:/bin','LANG=C.UTF-8','timeout','-k','4','900','unshare','--mount','--propagation','private','--net','--ipc','--pid','--fork','--kill-child','--mount-proc','/bin/bash','--noprofile','--norc',(H/'isolated.sh').relative_to(ROOT).as_posix(),nonce]
        p=subprocess.Popen(argv,cwd=ROOT,env={'SystemRoot':str(system.parent),'WINDIR':str(system.parent)},stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL);q=queue.Queue()
        def read():
            while raw:=p.stdout.readline(65537):q.put(raw)
            q.put(None)
        threading.Thread(target=read,daemon=True).start();yield _Chat(p,q,nonce,pick)
    finally:
        if p:
            if not p.stdin.closed:p.stdin.close()
            try:p.wait(timeout=20)
            except subprocess.TimeoutExpired:p.terminate();p.wait(timeout=12)
            p.stdout.close()
        mount.rmdir()

def fixture():
    used=set();out=[]
    for i in (0,1):
        with chat(i) as im:
            mid=im.ambiguous();d=im.confirm();f=im.finish(d,{'A-requester':TOTAL,'A-peer':REGIONS}[d['requesterId']]);ids={*f['sql']['persistedOrder'],*(v['conversation'] for v in f['views'].values()),f['permissions']['orgBOwnDm']};need(not used&ids,'cross_run_ids');used.update(ids)
            name=im.nonce+'-fixture.json';w=save_new(name,dict(scope='fixture-only: supplied amounts; NO DSH or model',pick=i,midpoint=mid['midpointReceipt'],chosen=d,proof=f));out.append(dict(pick=i,recipient=d['requesterId'],originEmployeeReplies=f['sql']['originEmployeeReplies'],midpoint=mid['midpointReceipt'],final=w))
    return dict(scope='IM fixture only, no DSH',runs=out,crossRunIdsDisjoint=True)
if __name__=='__main__':
    try:need(sys.argv[1:]==['--fixture'],'use_fixture');print(json.dumps(fixture(),ensure_ascii=True),flush=True)
    except Exception as e:
        code=str(e) if isinstance(e,ValueError) and re.fullmatch('[@a-zA-Z0-9_]{1,80}',str(e)) else type(e).__name__
        print(json.dumps({'failure':code}),flush=True);sys.exit(1)
