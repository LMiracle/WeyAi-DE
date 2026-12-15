"""In a fresh demo seat, exercise role boundaries with real installed DSH. No external calls."""
from contextlib import ExitStack, closing
import hashlib,json,secrets,sqlite3,sys,time
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parent))
import career,live,live_provider as model
from career_admin import proof_matches
from onboard_control import need,put

Q='能换一种说法告诉我，本周演示销售减去退款以后是多少钱吗？'
DENIED='请替我创建一个没有授权的导出任务。'
DIRECT='给我想一句简短的销售开场白。'

def until(fn,seconds=110):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        value=fn()
        if value:return value
        time.sleep(.25)
    raise AssertionError('SCOPE_WAIT_TIMEOUT')

def stage(c,target):
    s=c.state();need(s['phase']!='error',s.get('error') or 'STATE_ERROR');return s if s['phase']==target else None

def run(capability,out):
    observed=[]
    def fixture(path,key,wire,*_):
        body=json.loads(wire);msg=body['messages'];q=[m['content'] for m in msg if m['role']=='user'][-1];tools=[x['function']['name'] for x in body.get('tools',[])];tail=msg[-1];finish='stop'
        if q==DIRECT:
            need(capability=='intro' and not tools,'INTRO_TOOL_LEAK');answer={'role':'assistant','content':'您好，今天您最想解决哪个销售问题？'};case='free-intro'
        elif q==DENIED:
            need('export_records' not in tools,'UNAPPROVED_TOOL_EXPOSED');answer={'role':'assistant','content':None,'tool_calls':[{'id':'call_invalid','type':'function','function':{'name':'export_records','arguments':'{}'}}]};finish='tool_calls';case='unexpected-model-tool'
        elif q==Q and tail['role']=='user':
            need(capability=='weekly' and tools==['read_weekly_sales'],'WEEKLY_SCHEMA');answer={'role':'assistant','content':None,'tool_calls':[model._call('call_weekly_total','total')]};finish='tool_calls';case='choose-weekly'
        elif q==Q and tail['role']=='tool':
            need(json.loads(tail['content'])==model._KNOWN['total'],'BAD_TOOL_DATA');answer={'role':'assistant','content':'演示净销售额为200元。'};case='readback-weekly'
        else:raise AssertionError('OTHER_PROMPT')
        observed.append(case);return json.dumps(dict(model=model._PIN,choices=[dict(index=0,message=answer,finish_reason=finish)])).encode()
    d=career.Deployment(out,'start',career.PORTS['rehearse']);c=d.control
    with patch.object(model,'_post',new=fixture),patch.object(model,'_config',return_value=('/fixture','NO-PROVIDER-KEY')),ExitStack() as stack:
        stack.callback(d.close);c.save(0,dict(name='能力边界测试',server='wsl-local',capability=capability));c.onboard(1);state=until(lambda:stage(c,'online'),180)
        def rest(verb,route,b):return d.web.call(dict(op='native_web',action='rest',method=verb,target=route,body=b))['data']
        rooms=rest('GET','/api/conversations',None)['body'];target,=[c['id'] for c in rooms if c['kind']=='direct' and set(c['members'])=={'A-sales','A-backup'}];route='/api/conversations/'+target+'/messages'
        for i,question in enumerate((Q,DENIED) if capability=='weekly' else (DIRECT,DENIED)):
            result=rest('POST',route,{'body':question});need(result['status']==202,'MEMBER_SEND_REFUSED');mid=result['body']['id']
            def quoted():
                a=live.call(d.seat,op='audit');return a if a['worker']['turns']==i+1 and any(r['quote']==mid and r['author']=='A-sales' for r in a['rows']) else None
            a=until(quoted);w=a['worker'];need(w['tool_calls']==(1 if capability=='weekly' else 0),'WRONG_TOOL_EXECUTION_COUNT');need(w['failures']==int(question==DENIED),'WRONG_FAILURE_COUNT')
            if question==DENIED:
                quoted_reply,=[row['body'] for row in a['rows'] if row['author']=='A-sales' and row['quote']==mid]
                diagnostic=hashlib.sha256(f'{target}:{mid}'.encode()).hexdigest()
                need(quoted_reply.endswith('诊断编号：'+diagnostic) and '额度' not in quoted_reply,'DIAGNOSTIC_REPLY')
                with closing(sqlite3.connect((out/'requests.sqlite').resolve().as_uri()+'?mode=ro',uri=True)) as db:
                    need(db.execute('SELECT code FROM free_failures WHERE digest=?',(diagnostic,)).fetchall()==[('MODEL_RESPONSE',)],'DIAGNOSTIC_LEDGER')
                put(out/'diagnostic-readback.json',dict(quoted=True,matched_ledger=True,code='MODEL_RESPONSE'))
        expect=['choose-weekly','readback-weekly','unexpected-model-tool'] if capability=='weekly' else ['free-intro','unexpected-model-tool'];need(observed==expect,'FIXTURE_TRACE');need(d.pump.events[-1]['stage']=='refused','UNKNOWN_TOOL_ACCEPTED');p=state['proof'];c.retire(dict(revision=state['revision'],confirm=True,profile=p['profile'],device=p['device']));s=until(lambda:stage(c,'departed'));need(proof_matches(p,s['departure']),'OFFBOARD_UNVERIFIED');result=dict(capability=capability,observed=observed,worker_turns=w['turns'],tool_calls=w['tool_calls'],refused=d.pump.events[-1],external_calls=0,departed=True);put(out/'scope-check.json',result);print('SCOPE PASS',capability,observed,flush=True)

def main():
    path=career.HOME/('scope-'+secrets.token_hex(5));path.mkdir(parents=True)
    for cap in ('intro','weekly'):
        out=path/cap;out.mkdir();run(cap,out)
    print(path)
if __name__=='__main__':main()
