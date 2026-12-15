"""Windows opt-in native Cumora and metered DSH trial. This is NOT the offline sales console."""
import argparse, contextlib, hashlib, json, os, re, secrets, sqlite3, subprocess, sys, threading, time, webbrowser
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parent;sys.path.insert(0,str(HERE))
from launch import Seat
from live_provider import Provider, ProviderError, HELLO_TEXT
GRANT=ROOT/'qa/evidence/live-native-grant-20261211-a';LEDGER=GRANT/'usage.sqlite'

def sha(b):return hashlib.sha256(b).hexdigest()
def canon(x):return json.dumps(x,ensure_ascii=False,allow_nan=False,separators=(',',':'),sort_keys=True).encode()
def need(v,reason):
    if not v:raise RuntimeError(reason)
def call(seat,**v):
    r=seat.call(v);need(r.get('ok') is True,r.get('error','SEAT_ERROR'));return r['data']
def usage():
    if not LEDGER.exists():return 0
    with contextlib.closing(sqlite3.connect(LEDGER.as_uri()+'?mode=ro',uri=True)) as c:return c.execute('SELECT count(*) FROM usage').fetchone()[0]

def identity():
    names=('live.py','live_seat.py','live_release.py','live_relay.py','live_employee.py','live_worker.py','live_provider.py','live_web.py','live_web_inner.py','native-browser.mjs','bootstrap.py','launch.py')
    return {n:sha((HERE/n).read_bytes()) for n in names}

class Rehearsal:
    # Explicitly local-only, never an automatic fallback. Exercises Provider's real input projection.
    def complete(self,body):
        from live_provider import _project
        step,*_=_project(body);need(step==1,'REHEARSAL_ONLY');return {'choices':[{'message':{'role':'assistant','content':'这是本机演练答复，没有调用外部模型。'},'finish_reason':'stop'}]}

class Pump:
    def __init__(self,seat,provider):self.seat=seat;self.provider=provider;self.stop=threading.Event();self.events=[];self.error=None
    def run(self):
        try:
            while not self.stop.wait(.08):
                job=call(self.seat,op='model_take')
                if not job:continue
                try:
                    result=self.provider.complete(job['body']);record={'stage':'accepted','reply_digest':sha((result['choices'][0]['message'].get('content') or '').strip().encode())}
                except (ProviderError,RuntimeError) as exc:
                    reason=str(exc);record={'stage':'refused','reason':reason if re.fullmatch('[A-Z_]{1,40}',reason) else 'MODEL_REFUSED'};result={}
                self.events.append(record);call(self.seat,op='model_finish',id=job['id'],result=result)
        except Exception:self.error='MODEL_CHANNEL_CLOSED'

@contextlib.contextmanager
def running(provider,files):
    seat=Seat();th=None;pump=None
    try:
        seat.boot(native_live=True);review=call(seat,op='review');m=review['manifest'];need(sha(canon(m))==review['live'] and m['base']==review['base'] and m['owner']=='A-backup' and m['model']=='gpt-6.2-sol' and m['files']=={k:files[k] for k in ('live_worker.py','live_employee.py')},'APPROVAL_INPUT_MISMATCH')
        s=call(seat,op='deploy',live=review['live'],base=review['base']);need(s['online'] is True,'NOT_ONLINE');audit=call(seat,op='audit');need(audit['binding']['heartbeat'] is True and audit['binding']['device']==s['device'] and audit['binding']['employee']=='A-sales' and not audit['rows'],'EMPLOYEE_BINDING');print('INSTALLED AND ONLINE A-sales',flush=True)
        pump=Pump(seat,provider);th=threading.Thread(target=pump.run,daemon=True);th.start();yield seat,pump
    finally:
        if pump:pump.stop.set()
        if th:th.join(70)
        seat.close()
        if seat.cleaned:print('CLEANUP VERIFIED',seat.unit,flush=True)

def exclusive(p,data):
    with p.open('xb') as f:f.write(canon(data));f.flush();os.fsync(f.fileno())

def trial(seat,pump,url,out,real):
    before=usage() if real else 0
    run=subprocess.run(['node',str(HERE/'native-browser.mjs'),str(out)],input=url.encode('utf8'),cwd=ROOT,timeout=170)
    audit=call(seat,op='audit');worker=audit['worker'];rows=audit['rows'];original=[r for r in rows if r['author']=='A-backup' and r['body']==HELLO_TEXT];matched=[r for r in rows if len(original)==1 and r['author']=='A-sales' and r['quote']==original[0]['id']]
    bind=audit['binding']; public={'mode':'live' if real else 'local_rehearsal','release':audit['live'],'base':audit['base'],'binding':bind,'worker':{k:worker.get(k) for k in ('mode','online','turns','failures','tool_calls')},'browser_exit':run.returncode,'provider':list(pump.events),'before':before,'after':usage() if real else 0,'origin_count':len(original),'quoted_employee_replies':len(matched)}
    if matched:public.update(origin=original[0]['id'],reply=matched[0]['id'],reply_sha256=sha(matched[0]['body'].encode()))
    exclusive(out/'observations.json',public)
    need(run.returncode==0 and len(pump.events)==1 and pump.events[0].get('stage')=='accepted' and len(matched)==1 and public['reply_sha256']==pump.events[0]['reply_digest'] and worker['failures']==0 and worker['turns']==1 and worker['tool_calls']==0 and bind['heartbeat'] and worker['online'],'CHAT_NOT_VERIFIED')
    witness=json.loads((out/'ui.json').read_text(encoding='utf-8'));need(witness['origin']==public['origin'] and witness['reply']==public['reply'] and witness['reply_sha256']==public['reply_sha256'] and (not real or public['after']==before+1),'CHAT_READBACK');return public

def main():
    ap=argparse.ArgumentParser();ap.add_argument('mode',choices=['rehearse','first-real','start','stop']);ap.add_argument('--open',action='store_true');args=ap.parse_args();need(os.name=='nt' and __debug__,'WINDOWS_REQUIRED')
    from live_web import web
    GRANT.mkdir(parents=True,exist_ok=True);lease=GRANT/'current.json'
    if args.mode=='stop':
        info=json.loads(lease.read_text());exclusive(GRANT/('stop-'+info['id']),{});print('Stop requested for the native instance only.');return
    real=args.mode!='rehearse';files=identity();verified=GRANT/'offline-pass.json';attempt=secrets.token_hex(8);out=GRANT/attempt;out.mkdir()
    if real:
        need(verified.is_file() and json.loads(verified.read_bytes())['source']==files,'REHEARSAL_REQUIRED');need(args.mode!='first-real' or usage()==0,'FIRST_CALL_ALREADY_RESERVED');provider=Provider(ROOT,LEDGER)
    else:provider=Rehearsal()
    exclusive(out/'candidate.json',files)
    with running(provider,files) as (seat,pump), web(seat,port=18463) as url:
        # Print only the public origin. The native bridge owns any session bootstrap.
        need(isinstance(url,str) and url.startswith('http://127.0.0.1:18463/'),'WEB_ORIGIN');print('CUMORA READY on Windows loopback 18463',flush=True)
        if args.mode!='start':
            public=trial(seat,pump,url,out,real);exclusive(out/'pass.json',public);print('VERIFIED',args.mode,attempt,'reservations',public['after'],flush=True)
            if not real:
                tmp=out/'offline-pass.json';exclusive(tmp,{'source':files,'run':attempt});os.replace(tmp,verified);return
        if args.open:webbrowser.open(url)
        exclusive(lease,{'id':attempt});print('HUMAN SESSION READY; Ctrl+C or demo/stop-live.cmd',flush=True)
        try:
            while not (GRANT/('stop-'+attempt)).exists() and seat.proc.poll() is None and not pump.error:time.sleep(.5)
        except KeyboardInterrupt:pass
        finally:
            if json.loads(lease.read_bytes())['id']==attempt:lease.unlink()

if __name__=='__main__':
    try:main()
    except Exception as e:
        v=str(e);print('NATIVE TRIAL STOPPED:',v if re.fullmatch(r'[A-Za-z0-9_:@.\-]{1,90}',v) else type(e).__name__,flush=True);sys.exit(2)
