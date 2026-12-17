"""Run inside the Worker with --network none. Synthetic upstream, real MemOS."""
from types import SimpleNamespace as NS
from pathlib import Path
from tempfile import TemporaryDirectory
import json,hashlib,secrets
import memory_relay16 as relay
from memory16 import OwnerMemory
calls=[];receipts=[]
class Peer:
    data: dict
    def __init__(self,host,port,timeout):assert host=='fixture.invalid'
    def request(self,method,path,body,headers):
        assert headers['Authorization']=='Bearer '+secret
        b=json.loads(body);calls.append((path,b['model']))
        if path=='/v1/embeddings':
            assert b['model']=='kinfra-text-embedding-4b'
            self.data=dict(data=[dict(index=i,embedding=[.1]*128) for i,_ in enumerate(b['input'])])
        else:
            assert path=='/v1/chat/completions' and b['model']=='gpt-6.2-sol'
            self.data=dict(choices=[dict(message=dict(content='{"summary":"测试项目"}'))])
        self.data.update(usage=dict(prompt_tokens=3,completion_tokens=1))
    def getresponse(self):return NS(status=200,read=lambda size:json.dumps(self.data).encode())
    def close(self):pass
relay.HTTPSConnection=Peer
with TemporaryDirectory() as folder:
    for who in ('a','b'):
        secret=secrets.token_hex(16);host=NS(folder=Path(folder),bridge=NS(receipt=lambda *a:receipts.append(a)))
        model=NS(target=['openai','https://fixture.invalid/v1'],wey_token=True,name='gpt-6.2-sol',headers={'Authorization':'Bearer '+secret})
        m=OwnerMemory(host,dict(tenant='t',employee=who,owner='x',direct='r'),model,lambda:len(calls))
        old=len(calls);m.invoke('s1','m-1','请记住我希望海棠项目的所有验收报告使用蓝色封面。','好的，已记录蓝色封面的要求。')
        print(who,host.memory_status,len(calls[old:]));assert host.memory_status=='active'
        assert all(secret.encode() not in p.read_bytes() for p in Path(folder).rglob('*') if p.is_file())
        assert any(x[1]=='gpt-6.2-sol' for x in calls[old:]) and any(x[1]=='kinfra-text-embedding-4b' for x in calls[old:])
    assert len(calls)==len(receipts) and len(list(Path(folder).rglob('memory.db')))==2
