"""Weekly DM driver; API and fixture both use real, offline Cumora/PG. Stdlib only."""
import ctypes
import json
import queue
import re
import secrets
import subprocess
import sys
import threading
from contextlib import contextmanager
from pathlib import Path

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[3]
FIRST='帮我汇总本周销售。'
FOLLOW='再按区域拆开。'
MARK='SYNTH-A-MANAGER-ONLY'
CONFIRM='是，按退款日，单列退款。 '+MARK
LIMIT=32768


def need(ok,code):
    if not ok: raise ValueError(code)


def unique(pairs):
    result={}
    for k,v in pairs:
        need(k not in result,'duplicate_key');result[k]=v
    return result


def command(raw):
    need(len(raw)<=LIMIT and raw.endswith(b'\n'),'bad_line')
    m=json.loads(raw.decode('utf-8'),object_pairs_hook=unique)
    need(isinstance(m,dict) and isinstance(m.get('op'),str),'bad_command')
    op=m['op'];need(op in ('start','ask','total','regions'),'invalid_operation')
    need(set(m)==({'op'} if op=='start' else {'op','source','text'}),'bad_fields')
    return m


def safe_text(text):
    need(isinstance(text,str) and text==text.strip() and 0<len(text)<=2400,'invalid_text')
    need(not text.startswith('-') and not re.search(r'[\x00-\x08\x0b-\x1f\x7f]|SYNTH-(A-MANAGER|B-DM)-ONLY',text),'disclosure_or_control')
    need(len(text.encode('utf8'))<=12000,'text_limit')


def identifier(value):
    return isinstance(value,str) and bool(re.fullmatch('[A-Za-z0-9_-]{1,128}',value))


class _Chat:
    def __init__(self,proc,q):
        self.proc,self.q=proc,q;self.stage='start';self.initial=self.follow=self.manager=None

    def line(self,seconds):
        try:raw=self.q.get(timeout=seconds)
        except queue.Empty:raise ValueError('im_timeout') from None
        need(raw and len(raw)<=65536 and raw.endswith(b'\n'),'im_eof_or_oversize')
        s=raw.decode('utf8').rstrip('\r\n')
        if re.fullmatch('@(?:failed_\\w+|host_setup_failed)',s):raise ValueError(s)
        return s

    def input(self,event,author,text):
        v=json.loads(self.line(100 if event=='initial' else 45),object_pairs_hook=unique)
        need(isinstance(v,dict) and v.get('event')==event and isinstance(v.get('input'),dict),'im_event')
        row=v['input'];keys={'org_id','employee','author','conversation','message_id','text'}
        need(set(row)==(keys|{'reply_to','question_id'} if event=='manager' else keys),'input_shape')
        need([row[k] for k in ('org_id','employee','author','text')]==['A','A-sales',author,text],'input_principal')
        need(all(identifier(row[k]) for k in ('conversation','message_id')),'input_ids')
        return row

    def start(self):
        need(self.stage=='start','wrong_phase');self.stage='busy'
        need(self.line(35)=='@isolated','not_isolated');need(re.fullmatch(r'cache_blobs=\d+ npm=246 deb=4',self.line(180)),'offline_cache')
        self.initial=self.input('initial','A-requester',FIRST);self.stage='ask';return self.initial.copy()

    def send(self,op,source,text):
        need(op==self.stage,'wrong_phase');need(source==(self.follow if op=='regions' else self.initial),'wrong_source');safe_text(text)
        b=json.dumps({'op':op,'source':source,'text':text},ensure_ascii=False).encode()+b'\n';need(len(b)<=LIMIT,'frame_limit')
        self.stage='busy' # no retry after sending a possibly committed write
        self.proc.stdin.write(b);self.proc.stdin.flush()

    def ask(self,a,question):
        self.send('ask',a,question);m=self.input('manager','A-manager',CONFIRM)
        need(m['conversation']!=a['conversation'] and identifier(m['question_id']) and m['question_id']==m['reply_to'] and len({m['question_id'],m['message_id'],a['message_id']})==3,'manager_quote')
        self.question=question;self.manager=m;self.stage='total';return m.copy()

    def total(self,a,totalText):
        self.send('total',a,totalText);f=self.input('follow','A-requester',FOLLOW)
        need(f['conversation']==a['conversation'] and f['message_id']!=a['message_id'],'follow_binding')
        self.total_text=totalText;self.follow=f;self.stage='regions';return f.copy()

    def regions(self,follow,regionText):
        self.send('regions',follow,regionText);self.proc.stdin.close()
        need(self.line(45)=='@views_ok','view_readback');proof=json.loads(self.line(35),object_pairs_hook=unique)
        need(proof.get('event')=='verified' and proof.get('sqlVerified') is True and proof.get('viewsVerified') is True,'unverified')
        a,m,f=self.initial,self.manager,self.follow
        for who,dm,rows in [('requester',a['conversation'],[(a['message_id'],FIRST,None),(None,self.total_text,a['message_id']),(f['message_id'],FOLLOW,None),(None,regionText,f['message_id'])]),('manager',m['conversation'],[(m['question_id'],self.question,None),(m['message_id'],CONFIRM,m['question_id'])])]:
            view=proof['views'][who];need(view['conversation']==dm and len(view['rows'])==len(rows),'sql_view_binding')
            for got,(msg,text,quote) in zip(view['rows'],rows):
                need(identifier(got['id']) and (msg is None or msg==got['id']) and got['text']==text and got['quote']==quote,'sql_message_binding')
        need(self.proc.wait(timeout=25)==0,'namespace_exit');self.stage='done';return proof


@contextmanager
def chat():
    """One synthetic A employee deployment, two scoped DMs, independent per launch."""
    need(sys.platform=='win32','requires_windows_wsl');buf=ctypes.create_unicode_buffer(32768)
    n=ctypes.windll.kernel32.GetSystemDirectoryW(buf,len(buf));need(0<n<len(buf),'windows_system_directory')
    system=Path(buf.value);nonce=secrets.token_hex(8);mount=HERE/('ns-'+nonce);mount.mkdir()
    proc=None
    try:
        cmd=[str(system/'wsl.exe'),'-d','Ubuntu-22.04','--exec','/usr/bin/env','-i','PATH=/usr/sbin:/usr/bin:/bin','LANG=C.UTF-8','timeout','-k','4','900','unshare','--mount','--propagation','private','--net','--ipc','--pid','--fork','--kill-child','--mount-proc','/bin/bash','--noprofile','--norc',(HERE/'isolated.sh').relative_to(ROOT).as_posix(),nonce]
        proc=subprocess.Popen(cmd,cwd=ROOT,env={'SystemRoot':str(system.parent),'WINDIR':str(system.parent)},stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
        q=queue.Queue()
        def read():
            while raw:=proc.stdout.readline(65537):q.put(raw)
            q.put(None)
        thread=threading.Thread(target=read,daemon=True);thread.start();yield _Chat(proc,q)
    finally:
        if proc:
            if not proc.stdin.closed:proc.stdin.close()
            try:proc.wait(timeout=20)
            except subprocess.TimeoutExpired:proc.terminate();proc.wait(timeout=12)
            proc.stdout.close()
        mount.rmdir()


def fixture():
    with chat() as im:
        a=im.start();mgr=im.ask(a,'按退款日统计，并把退款单列吗？')
        need(mgr['question_id']==mgr['reply_to'] and mgr['question_id']!=mgr['message_id'],'fixture_quote')
        follow=im.total(a,'本周销售 230 元，退款 30 元，净额 200 元。')
        proof=im.regions(follow,'华东：销售 150 元，退款 20 元，净额 130 元；华南：销售 80 元，退款 10 元，净额 70 元。')
    return {'scope':'fixture: locally supplied answers; no DSH or model',**proof}


def jsonl():
    with chat() as im:
        for expected in ('start','ask','total','regions'):
            m=command(sys.stdin.buffer.readline(LIMIT+1));need(m['op']==expected,'wrong_phase')
            if expected=='start':v=im.start()
            else:v=getattr(im,expected)(m['source'],m['text'])
            print(json.dumps({'op':expected,'result':v},ensure_ascii=True),flush=True)

if __name__=='__main__':
    try:
        if sys.argv[1:]==['--fixture']:print(json.dumps(fixture(),ensure_ascii=True),flush=True)
        elif sys.argv[1:] in ([],['--jsonl']):jsonl()
        else:raise ValueError('use_fixture_or_jsonl')
    except Exception as e:
        code=str(e) if type(e) is ValueError and re.fullmatch('[@a-z_]{1,80}',str(e)) else type(e).__name__
        print(json.dumps({'failure':code}),flush=True);sys.exit(1)
