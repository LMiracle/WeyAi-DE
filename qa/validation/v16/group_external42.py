"""Run inside the worker image with --network none. Only the model transport is a fixture."""
import sys,io,json,time,tempfile,hashlib,uuid
from pathlib import Path
from types import SimpleNamespace
sys.path[:0]=['/app/de-client/enterprise16','/app/runtime16','/app/de-client/resident']
from worker16 import TextHost,GroupTurn,routing,encode
import local_provider,employee_dsh
calls=[]
class Fake:
    def __init__(self,*args,**kwargs):pass
    def request(self,method,path,data,headers):
        assert path=='/v1/chat/completions' and headers['Authorization']=='Bearer isolated'
        req=json.loads(data);text=json.dumps(req['messages'],ensure_ascii=False)
        assert 'PRIVATE_MARKER' not in text and not req.get('tools') and req['store'] is False
        calls.append(text)
    def getresponse(self):
        base=dict(id='qa',model='gpt-6.2-sol',object='chat.completion.chunk',created=int(time.time()))
        rows=[dict(base,choices=[dict(index=0,delta={'role':'assistant','content':'GROUP_OK'},finish_reason=None)]),dict(base,choices=[dict(index=0,delta={},finish_reason='stop')],usage=dict(prompt_tokens=8,completion_tokens=2,total_tokens=10))]
        result=io.BytesIO((''.join('data: '+json.dumps(x)+'\n\n' for x in rows)+'data: [DONE]\n\n').encode());result.status=200;return result
    def close(self):pass
local_provider.HTTPSConnection=Fake
with tempfile.TemporaryDirectory() as tmp:
    p=dict(owner='A-backup',model='local',name='小莫',role='助理',agent='',rules='',memory='PRIVATE_MARKER',soul='')
    h=TextHost(None,Path(tmp),dict(profile=p,digest=hashlib.sha256(encode(p)).hexdigest()));h.external=True;h.dsh_workspace=True
    b=dict(tenant='tenant',workspace='tenant',employee='emp',owner='owner',group='room',direct='dm',contact='emp',employees=[dict(id='emp',name='小莫',role='助理')],plugins=['tool-fs','tool-fs-search','tool-todo'],sealedGrant=True)
    model=SimpleNamespace(name='gpt-6.2-sol',external=True,wey_token=True,target=['openai','https://fixture.invalid/v1'],headers={'Authorization':'Bearer isolated'})
    employee_dsh.attach(h,model,b);h.bridge.bind_cost(1,100,False);h.resume(time.time()+600)
    try:
        for i,text in enumerate(['@小莫 订单A','你好','请解释“验收”','小莫今天好','@小莫 订单B']):
            turn=GroupTurn(h,*routing(dict(b,group='other' if i==4 else 'room')),'computer','assignment',open_room=True)
            page=dict(turn.binding,next=i+1,basis=dict(tail=i+1,clock=str(uuid.uuid4()),roster=str(uuid.uuid4())),message=dict(id='m-test'+str(i),sequence=i+1,author='colleague',agents=['emp'],body=text))
            result=turn.prepare(page);assert result and result['text']=='GROUP_OK',result
            assert turn.prepare(page) is None
        assert len(calls)==5 and '订单A' in calls[0] and '订单A' not in calls[-1] and '订单B' in calls[-1]
        print('PASS DSH external group, non-owner, free text, dedupe, separate rooms, no private memory or tools')
    finally:h.dsh_close();h.bridge.close()
