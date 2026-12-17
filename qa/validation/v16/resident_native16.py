"""Run only in disposable worker with /tmp tmpfs. Use actual local Ollama."""
import sys,time,secrets,os
from pathlib import Path
from types import SimpleNamespace
sys.path[:0]=['/app/de-client/resident','/app/runtime16']
from employee_dsh import attach
from model_bridge import ModelBridge
from resident_capability import Workspace
from employee_identity import DOCS
folder=Path('/tmp/employee');folder.mkdir();ws=Workspace(folder/'files')
bridge=ModelBridge(folder,'a'*64,'local',12);bridge.bind_cost(1,12,False);bridge.activate(time.time()+600)
h=SimpleNamespace(folder=folder,workspace=ws,bridge=bridge,profile=dict(name='小夏',role='销售',**{x:'测试' for x in DOCS}))
m=SimpleNamespace(name='qwen2.5:1.5b',target=['ollama','http://host.docker.internal:'+sys.argv[1]],external=False)
b=dict(tenant='demo',employee='tester',direct='dm',plugins=[])
attach(h,m,b);assert callable(h.dsh_close)
value=secrets.token_hex(3)
def send(n,text):
    answer=h.dsh_reply(dict(origin='m-qa'+str(n),messages=[dict(role='user',content=text)]));assert answer.strip();return answer
try:
    send(1,'记住代号 '+value+'。请回复收到。');pid=h.dsh_pid();assert pid
    send(2,'只回复好的');assert h.dsh_pid()==pid
    print('PASS same PID',pid,flush=True)
    h.dsh_close();attach(h,m,b)
    reply=send(3,'我告诉你的代号是什么？请只回复代号。');assert h.dsh_pid()!=pid and h.dsh_resumed() and value in reply,reply[:64]
    print('PASS native resume',flush=True)
    result=h.dsh_group('m-qag','group','请回复收到。','仅中文回答。')
    assert result and value not in result and bridge.used()==4
    print('PASS isolated group + budget',bridge.usage16())
finally:h.dsh_close();bridge.close()
