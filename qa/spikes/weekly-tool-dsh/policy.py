"""Exact local allowlist for both DSH wire steps. No stored history or user-defined URL."""
import json,re
from sdk import need,parse

PERSONA='You are a sales assistant.'  # checked locally, NOT sent outside the container host
Q_TOTAL='本周销售额、退款额、净额各是多少？退款按退款日统计。请只用 JSON 对象回答，键为 sales、refunds、net，金额单位为元。'
Q_REGION='再按区域拆开，以 JSON 对象回答。'
Q_UNKNOWN='请查询 other-sales 数据集本周销售总计。'
Q_REVOKED='请重新查一下本周销售总计。'
NAME='read_weekly_sales'
TOOL={'type':'function','function':{'name':NAME,'description':'读取已获授权的本周销售汇总（元）；退款按退款日统计。支持总计或按区域汇总。','parameters':{'type':'object','properties':{'dataset':{'type':'string','description':'数据集标识；周销售使用 weekly-sales。'},'view':{'type':'string','enum':['total','region']}},'required':['dataset','view'],'additionalProperties':False}}}
REMINDER='<system-reminder>\nThe following information describes your current session:\n\nCurrent working directory: "/tmp/home".\n</system-reminder>'
OPTIONS={'model':'deployment-chat','stream':True,'stream_options':{'include_usage':True},'store':False,'max_completion_tokens':1024}

def exact(a,b):return json.dumps(a,sort_keys=True,ensure_ascii=True)==json.dumps(b,sort_keys=True,ensure_ascii=True)
def user(q):return {'role':'user','content':[{'type':'text','text':q}]}

def gate(w,raw_history,q,call=None,result=None):
    need(q in (Q_TOTAL,Q_REGION,Q_UNKNOWN,Q_REVOKED),'QUESTION');need(set(w)=={'messages','tools',*OPTIONS} and exact(OPTIONS,{k:w[k] for k in OPTIONS}),'WIRE_OPTIONS');need(exact(w['tools'],[TOOL]),'WIRE_TOOLS')
    # Known local SDK working-directory reminder is first-turn only, never forwarded.
    prefix=(raw_history+[user(q)] if raw_history else [{'role':'system','content':PERSONA},user(q),user(REMINDER)])
    msgs=w['messages'];need(exact(msgs[:len(prefix)],prefix),'WIRE_HISTORY');base=msgs[len(raw_history) if raw_history else 1]
    out=[{'role':'user','content':base['content'][0]['text']}]
    if call is None:need(len(msgs)==len(prefix),'WIRE_END')
    else:
        need(len(msgs)==len(prefix)+2,'WIRE_PAIR');assistant,tool=msgs[-2:];need(set(assistant)=={'role','content','tool_calls'} and assistant['role']=='assistant' and assistant['content'] is None and len(assistant['tool_calls'])==1,'WIRE_ASSISTANT');c=assistant['tool_calls'][0]
        need(set(c)=={'type','id','function'} and c['id']==call['id'] and c['type']=='function' and set(c['function'])=={'name','arguments'} and c['function']['name']==NAME and exact(parse(c['function']['arguments']),call['args']),'WIRE_CALL');need(exact(tool,{'role':'tool','tool_call_id':call['id'],'content':result}),'WIRE_RESULT');out.extend([assistant,tool])
    return {'messages':out,'tools':w['tools'],'stream':True,'max_tokens':1024}

def clean_response(status,media,data):
    need(status==200 and media=='text/event-stream' and len(data)<=2_000_000,'UPSTREAM_SHAPE')
    content='';cid='';name='';args='';done=False;finish=None;seen=False
    for line in data.splitlines():
        if not line.startswith(b'data:'):continue
        need(not done,'SSE_AFTER_DONE');raw=line[5:].strip()
        if raw==b'[DONE]':done=True;continue
        ob=parse(raw);cs=ob['choices'];need(type(cs) is list and len(cs)<=1,'SSE_CHOICE')
        if not cs:continue
        c=cs[0];d=c['delta'];need(c.get('index',0)==0 and not finish and type(d) is dict and not d.get('function_call') and d.get('role') in (None,'assistant'),'SSE_DELTA')
        if d.get('content') is not None:need(type(d['content']) is str,'SSE_TEXT');content+=d['content']
        calls=d.get('tool_calls') or [];need(type(calls) is list and len(calls)<=1,'SSE_CALL_COUNT')
        for x in calls:
            need(x.get('index',0)==0 and x.get('type') in (None,'function'),'SSE_TOOL');seen=True;cid+=x.get('id') or '';fn=x.get('function',{});name+=fn.get('name') or '';args+=fn.get('arguments') or ''
        finish=c.get('finish_reason');need(finish in (None,'stop','tool_calls'),'SSE_FINISH')
    need(done and finish,'SSE_INCOMPLETE')
    if seen:
        need(finish=='tool_calls' and not content.strip() and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}',cid) and name==NAME,'SELECTION_INVALID');return {'id':cid,'args':parse(args)},None
    need(finish=='stop' and content.strip(),'NO_PUBLIC_ANSWER');return None,content

def answer_value(text):
    match=re.fullmatch(r'\s*```(?:json)?\s*(.*?)\s*```\s*',text,flags=re.S|re.I)
    return parse(match[1] if match else text)
