"""One first-turn total, not the conversation fixture's clarification/region sequence."""
from contextlib import contextmanager
import queue
import threading
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace

H=Path(__file__).resolve().parent; R=H.parents[2]; S=R/'qa/spikes'
sys.path.insert(0,str(H.parent/'conversations'))
from native import Session, PERSONA, OPTIONS, TOOL, REMINDER, NAME, user, exact, clean_response, parse
import host as host_module
from run import verify_audit
sys.path.insert(0,str(S/'ambiguous-dm'))
from selected_turn import model
from binding import session

@contextmanager
def host_on_d(sid,work):
    # host.py uses the same C: subtree for immutable pins and TemporaryDirectory.
    # Override only this module's allocation (never tempfile globals / original inputs).
    assert work.parent==H and work.is_dir() and work.drive.upper()=='D:'
    original=host_module.tempfile
    def local_tmp(*,dir,prefix):
        assert Path(dir).name=='scratch' and prefix=='weekly-dsh-'
        return tempfile.TemporaryDirectory(dir=work,prefix=prefix)
    host_module.tempfile=SimpleNamespace(TemporaryDirectory=local_tmp)
    try:
        with host_module.host(PERSONA,sid) as holder:yield holder
    finally:host_module.tempfile=original

@contextmanager
def one(source,work):
    assert source['org']=='A' and source['employee']=='A-sales' and source['author']=='A-requester' and source['text']=='汇总本周销售净额。'
    sid=session(dict(org_id=source['org'],employee=source['employee'],conversation=source['room']))
    with host_on_d(sid,work) as h, model() as send:
        previous_threads=set(threading.enumerate());rt=Session(h,sid,send);e=rt.e
        # SDK starts one stdout and one stderr reader. Hold them through restart and drain both at EOF.
        readers=set(threading.enumerate())-previous_threads;assert len(readers)==2
        text=source['text'];rpc=e.prompt(text)
        e.wait(lambda:len(e.wires)==1 and rpc in e.replies)
        mid=e.replies.pop(rpc)['messageId'];inserted=[x for v in e.events if v['type']=='agent/inbox/spliced' for x in v['data']['inserted']]
        assert len(inserted)==1 and inserted[0]['id']==mid and inserted[0]['content']==[{'type':'text','text':text}]
        base=[{'role':'system','content':PERSONA},user(text),user(REMINDER)];public=[{'role':'user','content':text}]
        def relay(i,extra):
            assert exact(e.wires[i],dict(OPTIONS,messages=base+extra,tools=[TOOL]))
            data=send({'messages':public+extra,'tools':[TOOL]});call,ans=clean_response(200,'text/event-stream',data);e.reply(i+1,data);return call,ans
        call,_=relay(0,[]);assert call['args']=={'dataset':'weekly-sales','view':'total'};cid=call['id']
        e.wait(lambda:len(e.wires)==2 and len(e.audits)>=6 and any(x['type']=='tool/result' for x in e.events)); verify_audit(e.audits,sid,cid,True)
        am,tc,tr=[v['data'] for v in e.events if v['type'] in ('assistant/message','tool/call','tool/result')];block,=am['message']['content'];assert am['message']['source']['kind']=='model' and block['id']==tc['callId']==cid and block['name']==tc['name']==NAME and parse(block['arguments'])==parse(tc['arguments'])==call['args']
        msg=tr['message'];assert msg['source']=={'kind':'tool','callId':cid} and msg['isError'] is False
        extra=[{'role':'assistant','content':None,'tool_calls':[{'type':'function','id':cid,'function':{'name':NAME,'arguments':block['arguments']}}]},{'role':'tool','tool_call_id':cid,'content':msg['content'][0]['text']}]
        second,ans=relay(1,extra);assert second is None and 0<len(ans)<300
        e.wait(lambda:any(x['type']=='turn/end' for x in e.events));e.request('session/wait',{'sessionId':sid});chain=[x for x in e.events if x['type'] in ('turn/start','assistant/message','tool/call','tool/result','turn/end')];assert chain[-2]['data']['message']['content']==[{'type':'text','text':ans}] and chain[-1]['data']['reason']=={'kind':'completed'}
        proof=dict(event='native',sid=sid,origin=source['id'],input=text,answer=ans,runtime=rt.runtime,container=rt.container,productHashes=rt.hashes,model='local scripted stdio',sdkPromptId=mid,wireCount=len(e.wires),audit=list(e.audits),chain=chain)
        def finish():
            e.request('shutdown',{});rc=e.proc.wait(timeout=15);assert rc==0
            for reader in readers:reader.join(5);assert not reader.is_alive(), 'SDK_READER_AT_EOF'
            eof=0
            while True:
                try:k,line=e.q.get_nowait()
                except queue.Empty:break
                if k=='eof':eof+=1
                else:assert k=='sdk' and parse(line).get('method')!='session.event','UNCOUNTED_SDK_EVENT_OR_TOOL_AUDIT'
            assert eof==1
            return dict(event='native-end',sdkExit=rc,readersAtEOF=len(readers),toolCalls=[v['data']['callId'] for v in e.events if v['type']=='tool/call'],wireCount=len(e.wires),audit=e.audits)
        yield proof, finish
