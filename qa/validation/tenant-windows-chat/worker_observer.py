"""Optional QA-only site hook: exception location, no locals or exception text."""
import collections
import os
import re
import sys

if sys.argv[0] == '/svc/tenant_worker.py':
    history = collections.deque(maxlen=48)
    quota_errors=('ENOSPC','EDQUOT','EACCES','EPERM','ENOENT','EAGAIN','SQLITE_FULL','SQLITE_CANTOPEN')
    def summary(msg):
        import json
        rendered=json.dumps(msg,ensure_ascii=True)[:65536]
        return [k for k in quota_errors if re.search(r'(?<![A-Za-z0-9_])'+k+r'(?![A-Za-z0-9_])',rendered)]
    def bounded(stage,**fields):
        s=os.statvfs('/state');history.append(dict(stage=stage,avail_kib=s.f_bavail*s.f_frsize//1024,**fields))

    def record(frame, event, arg):
        filename = frame.f_code.co_filename
        if not filename.startswith('/svc/'):
            return None
        if filename=='/svc/engine.py' and frame.f_code.co_name=='rpc' and event in ('call','return','exception'):
            m=frame.f_locals.get('method');msg=frame.f_locals.get('msg',{});wire=frame.f_locals['self']
            if m in ('initialize','session/prompt','session/wait','shutdown'):
                err=msg.get('error',{}) if type(msg) is dict else {};num=err.get('code') if type(err) is dict else None
                bounded('rpc_'+event,method=m,code=num if type(num) is int and abs(num)<65536 else None,reasons=summary(err),id_match=msg.get('id')==wire.seq,has_result='result' in msg)
                if event=='return' and m=='session/wait':
                    for e in wire.events:
                        if e.get('type')=='turn/end':bounded('turn_end',completed=e['data']['reason'].get('kind')=='completed',reasons=summary(e))
        if event == 'exception':
            cls, value, _ = arg
            if cls.__name__ not in ('StopIteration', 'GeneratorExit'):
                name = cls.__name__
                if name == 'EngineError' and len(value.args) == 1 and type(value.args[0]) is str:
                    # Only known stable diagnostic labels, never arbitrary errors.
                    code = value.args[0]
                    if re.fullmatch(r'SDK_RPC_(?:initialize|session_prompt|session_wait|shutdown)|CLI_VERSION|SDK_EXIT|SDK_FAILURE|SDK_EOF|MODEL_CONTEXT|MODEL_PERSONA|MODEL_HTTP|SDK_TURN_INCOMPLETE', code):
                        name = code
                if re.fullmatch('[A-Za-z_][A-Za-z0-9_]{1,40}', name):
                    history.append(f'{filename.rsplit("/",1)[-1]}:{frame.f_lineno}:{name}')
        elif event == 'call' and frame.f_code.co_name == 'event' and frame.f_locals.get('name') == 'stopped':
            import json
            fd=os.open('/state/qa-turn-facts.json',os.O_NOFOLLOW|os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
            with os.fdopen(fd,'w') as stream:json.dump(list(history),stream)
        return record

    sys.settrace(record)
