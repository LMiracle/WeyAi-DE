"""Worker integration: failed first turn, same SID, fresh runtime, real Ollama."""
from runtime16 import Runtime,config
from local_provider import local_provider
from pathlib import Path
import secrets
sid='de-'+secrets.token_hex(12)
home=Path('/tmp/home');model='qwen2.5:1.5b'
marker='DM'+secrets.token_hex(3).upper()
calls=[];receipts=[]
def reserve():
    calls.append(1)
    if len(calls)==1:raise ValueError('QA_FIRST_FAILURE')
    return 'second'
for turn in range(2):
    with local_provider('http://host.docker.internal:18673',model,reserve,lambda *args:receipts.append(args)) as server:
        r=Runtime(home,Path('/tmp/work'),config('只逐字复述当前用户指定的代号，不使用任何工具。',server.url,model,[]),model)
        try:
            resume=r.resume_existing(home,sid)
            assert len(calls)==turn
            if not turn:
                try:r.prompt(sid,'第一条测试消息')
                except ValueError:assert server.fault=='QA_FIRST_FAILURE'
                else:raise AssertionError('expected first failure')
            else:
                reply=r.prompt(sid,'私聊消息：请原样重复以下字符串，不要解释或介绍自己：'+marker)
                print('resume, reply, calls, receipts:',resume,repr(reply[:90]),marker,len(calls),len(receipts))
                assert resume and marker==reply.strip() and len(calls)==2 and len(receipts)==1
                print('PASS same SID restored; 1 new request, 1 usage receipt, correct marker')
        finally:
            try:r.rpc('shutdown',{});r.p.wait(8)
            finally:r.close()
