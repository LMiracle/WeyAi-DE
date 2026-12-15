"""One bounded Cumora DM transaction. Stdout is JSONL; stderr is allowlisted metadata."""
import json
import os
from pathlib import Path
from queue import Empty, Queue
import re
import subprocess as sp
import sys
import threading
import time

SRC=Path('qa/spikes/t03-im-bridge')
ID=re.compile(r'[A-Za-z0-9_-]{1,128}')
LIMIT=2048

class Failure(Exception): pass

def need(test, code):
    if not test: raise Failure(code)

def emit(row): print(json.dumps(row,separators=(',',':')), flush=True)
def note(text): print('T03 '+text, file=sys.stderr, flush=True)

def decode(line, error):
    def unique(pairs):
        row={}
        for k,v in pairs:
            need(k not in row,error);row[k]=v
        return row
    try:
        need(len(line)<=LIMIT and line.endswith(b'\n'),error)
        data=json.loads(line.decode('utf-8'),object_pairs_hook=unique);need(type(data) is dict,error);return data
    except (UnicodeError,ValueError,RecursionError): raise Failure(error) from None

def deadline_queue(fn):
    q=Queue(1)
    def run():
        try: q.put(fn())
        except (ValueError,OSError): q.put(None)
    threading.Thread(target=run,daemon=True).start();return q

def read_worker(fd):
    # os.read (not BufferedReader): an unfinished line on a pipe must not hold
    # a Python IO lock during process shutdown. Bytes beyond line 1 are ignored.
    data=bytearray()
    while len(data)<LIMIT:
        part=os.read(fd,1)
        if not part: break
        data.extend(part)
        if part==b'\n': break
    return bytes(data)

def bound_reply(first,nonce,timeout=160):
    try: line=deadline_queue(lambda:read_worker(0)).get(timeout=timeout)
    except Empty: raise Failure('worker_timeout') from None
    need(line,'worker_input');reply=decode(line,'worker_input')
    need(reply==dict(conversation=first['conversation'],message_id=first['message_id'],answer='DE-'+nonce),'worker_input')
    return reply

def next_record(q,end):
    remaining=end-time.monotonic();need(remaining>0,'backend_timeout')
    try: line=q.get(timeout=remaining)
    except Empty: raise Failure('backend_timeout') from None
    need(line and len(line)<=LIMIT and line.endswith(b'\n'),'backend_eof')
    return line.rstrip(b'\r\n')

def main(nonce):
    need(isinstance(nonce,str) and re.fullmatch('[0-9a-f]{16}',nonce),'nonce')
    need(SRC.resolve()==Path(__file__).resolve().parent and (SRC/'isolated.sh').is_file(),'project_root')
    m=SRC/'mount';m.mkdir(exist_ok=True);need(not m.is_symlink() and not any(m.iterdir()),'mount_not_empty')
    # No inherited host provider config, no WSLENV import, no login/profile shell.
    if os.name=='nt':
        import ctypes
        buf=ctypes.create_unicode_buffer(32768)
        size=ctypes.windll.kernel32.GetSystemDirectoryW(buf,len(buf));need(0<size<len(buf),'windows_system_directory')
        systemdir=Path(buf.value);system=str(systemdir.parent)
        launcher=[str(systemdir/'wsl.exe'),'-d','Ubuntu-22.04','--exec']
        env={'SystemRoot':system,'WINDIR':system}
    else:
        launcher=[];env={}
    cmd=launcher+['/usr/bin/env','-i','PATH=/usr/sbin:/usr/bin:/bin','LANG=C.UTF-8','timeout','-k','4','340','unshare','--mount','--propagation','private','--net','--pid','--fork','--kill-child','--mount-proc','/bin/bash','--noprofile','--norc',SRC.as_posix()+'/isolated.sh',nonce]
    proc=sp.Popen(cmd,env=env,stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.DEVNULL,bufsize=0)
    q=Queue(12)
    def collect():
        try:
            while True:
                line=proc.stdout.readline(LIMIT+1);q.put(line)
                if not line or len(line)>LIMIT: return
        except OSError:q.put(b'')
    threading.Thread(target=collect,daemon=True).start()
    phase=0;first=None;final=None
    end=time.monotonic()+150
    try:
        while final is None:
            line=next_record(q,end)
            if phase==0 and line==b'@isolated': note('network=lo_only storage=private_tmpfs');phase=1;continue
            if phase==1 and re.fullmatch(rb'cache_blobs=[1-9][0-9]{0,3} npm=246 deb=4',line):
                note('pin=c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b '+line.decode());phase=2;continue
            if line in {b'@failed_'+x for x in (b'namespace',b'cache',b'postgres',b'redis',b'mount',b'bootstrap',b'assign',b'send',b'binding',b'device_pair',b'device_activate',b'device_observe',b'device_reply',b'history',b'outsider',b'sql',b'teardown',b'reject_sql')} or line==b'@host_setup_failed':
                raise Failure(line[1:].decode())
            if phase==2:
                first=decode(line+b'\n','input_event'); dm=first.get('conversation');mid=first.get('message_id')
                need(isinstance(dm,str) and ID.fullmatch(dm) and isinstance(mid,str) and ID.fullmatch(mid),'input_event')
                need(first==dict(event='input',org_id='A',employee='A-sales',conversation=dm,message_id=mid,text='Reply with only DE-'+nonce+'.'),'input_event')
                note('device_wake=message.new runtime_context=200 source=A-requester employee=A-sales')
                emit(first)
                try: reply=bound_reply(first,nonce)
                except Failure:
                    # Send explicit non-action rather than depending on WSL's stdin EOF semantics.
                    proc.stdin.write(b'{}\n');proc.stdin.close()
                    if next_record(q,time.monotonic()+15)==b'@rejected_without_reply' and proc.wait(timeout=10)==23: note('rejected_sql_sales_posts=0')
                    raise
                proc.stdin.write(json.dumps(reply,separators=(',',':')).encode()+b'\n');proc.stdin.close()
                end=time.monotonic()+40;phase=3;continue
            if phase==3 and line==b'@history_ok':
                note('runtime_cli_reply=200 exit=0 quoted_original=true')
                note('requester_history=2 outsider_http=404');phase=4;continue
            if phase==4 and line==b'@sql_ok':note('sql_request=1 sql_reply=1 sql_dm_rows=2 llm_calls=0 agent_runs=0');phase=5;continue
            if phase==5:
                final=decode(line+b'\n','verified_event');aid=final.get('answer_id')
                need(isinstance(aid,str) and ID.fullmatch(aid) and aid!=first['message_id'] and final.get('sql_matched') is True and final.get('result') is True,'verified_event')
                need(final==dict(event='verified',result=True,conversation=first['conversation'],answer_id=aid,employee='A-sales',sql_matched=True),'verified_event');continue
            raise Failure('backend_protocol')
        need(proc.wait(timeout=15)==0,'namespace_exit');emit(final)
    finally:
        if not proc.stdin.closed: proc.stdin.close()
        if proc.poll() is None:
            try: proc.wait(timeout=3)
            except sp.TimeoutExpired:proc.kill();proc.wait(timeout=5)

if __name__=='__main__':
    try: main(sys.argv[1] if len(sys.argv)==2 else None)
    except Failure as err:note('error='+str(err));sys.exit(2)
    except (OSError,KeyError,sp.SubprocessError):note('error=transport');sys.exit(2)
    except KeyboardInterrupt:note('error=interrupted');sys.exit(130)
