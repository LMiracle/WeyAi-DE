"""Read the original SDK, employee, user, PostgreSQL and SQLite observations; no services."""
import hashlib
import json
from pathlib import Path
import sys

H = Path(__file__).resolve().parent
R = H.parents[2]
Q = '汇总本周销售净额。'

def check(path):
    receipt = json.loads((path/'receipt.json').read_bytes())
    assert receipt.get('nativeRuntime') == 'deepseek-harness-sdk-runtime', 'missing actual DSH runtime/tool evidence'
    events = [json.loads(line) for line in (path/'raw.jsonl').read_bytes().splitlines()]
    assert [x['event'] for x in events] == ['ready','prompt','native','before-exit','after-exit','restarted','reconciled','native-end']
    ready, prompt, native, pre, post, restarted, final, end = events
    q = prompt['source']; dm=q['room']; origin=q['id']; key=['A','A-sales',dm,origin,'A-requester']
    assert q['text']==Q and q['org']=='A' and q['employee']=='A-sales' and q['author']=='A-requester'
    sid='de-'+hashlib.sha256(json.dumps(['A','A-sales',dm]).encode()).hexdigest()[:24]
    assert native['sid']==sid and native['origin']==origin and native['runtime']==receipt['nativeRuntime']
    audit=native['audit']; chain=native['chain']; call,=[e['data'] for e in chain if e['type']=='tool/call']; result,=[e['data']['message'] for e in chain if e['type']=='tool/result']; cid=call['callId']
    assert native['container']['network']=='none' and native['container']['readOnlyRoot'] and native['container']['capDrop']==['ALL']
    assert call['name']=='read_weekly_sales' and json.loads(call['arguments'])=={'dataset':'weekly-sales','view':'total'}
    assert [a['type'] for a in audit]==['decision','data-open','data-read','data-open','data-read','complete']
    assert audit[0]['allow'] is True and [a['file'] for a in audit if a['type']=='data-read']==['sales.csv','refunds.csv']
    assert all((a['callId'],a['sessionId'],a['revision'])==(cid,sid,1) for a in audit)
    assert result['isError'] is False and result['toolCallId']==cid and result['source']=={'kind':'tool','callId':cid}
    value=json.loads(result['content'][0]['text']); assert value==json.loads((R/'qa/fixtures/sales-week/expected.json').read_bytes())['total']
    answer='本周销售%d元，退款%d元，净额%d元。'%(value['sales'],value['refunds'],value['net'])
    assert [x['type'] for x in chain]==['turn/start','assistant/message','tool/call','tool/result','assistant/message','turn/end']
    assert chain[-1]['data']['reason']=={'kind':'completed'} and chain[-2]['data']['message']['content']==[{'type':'text','text':answer}]
    assert native['input']==Q and native['answer']==answer
    a=pre['effect']; reply=a['messageId']; assert reply!=origin and [a[k] for k in ['companyId','authorId','conversationId','quotedMessageId']]==['A','A-sales',dm,origin]
    rows=[{'id':origin,'dm':dm,'author':'A-requester','body':Q,'quote':None},{'id':reply,'dm':dm,'author':'A-sales','body':answer,'quote':origin}]
    assert ready['pid'] != restarted['pid'] and ready['computer']==restarted['computer'] and ready['deviceHash']==restarted['deviceHash'] and ready['who']==restarted['who']=='A-sales'
    assert pre['pid']==post['pid']==ready['pid'] and post['exit']==23 and post['signal'] is None and final['pid']==restarted['pid'] and final['exit']==0 and final['signal'] is None
    assert len({x['sql']['backend'] for x in (pre,post,final)})==3
    for x in (pre,post,final):
        assert x['userRows']==x['sql']['rows']==rows and x['sql']['total']==2 and x['sql']['runs']==x['sql']['llm']==0
        assert len(x['operations'])==(3 if x is final else 2)
        assert x['operations']==[['produce',origin,ready['pid']],['post',origin,ready['pid']]]+([['lookup',origin,restarted['pid']]] if x is final else [])
        expected=[{'key':key,'state':'sent','draft':None,'replyId':reply}] if x is final else [{'key':key,'state':'delivery_unknown','draft':answer,'replyId':None}]
        assert x['sqlite']==expected
        import sqlite3
        snap=(path/(x['event']+'.sqlite')).resolve();assert x['snapshot']=={'file':snap.name,'sha256':hashlib.sha256(snap.read_bytes()).hexdigest()}
        with sqlite3.connect(snap.as_uri()+'?mode=ro&immutable=1',uri=True) as db:
            assert [dict(key=json.loads(k),state=s,draft=d,replyId=r) for k,s,d,r in db.execute('SELECT k,state,draft,reply_id FROM dm_receipts')]==expected
    assert final['result']=={'state':'sent','replyId':reply}
    assert end['readersAtEOF']==2 and end['sdkExit']==0 and end['audit']==audit and end['toolCalls']==[cid] and end['wireCount']==native['wireCount']==2
    assert receipt['namespaceExit']==0 and receipt['namespaceMarkers'][0]=='@isolated'
    return {'result':'PASS','questions':1,'quotedReplies':1,'nativeToolCalls':len(end['toolCalls']),'nativeDataReads':[a['file'] for a in audit if a['type']=='data-read'],'employeeExits':[post['exit'],final['exit']],'sdkExit':end['sdkExit'],'namespaceExit':receipt['namespaceExit']}

if __name__=='__main__':
    assert __debug__ and len(sys.argv)==2
    print(json.dumps(check(Path(sys.argv[1])),ensure_ascii=False))
