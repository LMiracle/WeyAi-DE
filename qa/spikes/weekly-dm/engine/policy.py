"""Egress policy: compare every raw body field and DSH message; never append prior turns."""
import json
import re

PERSONA = ('你是周销售报表助手。仅用当前问题、同一会话上文和给定的授权汇总事实作答。'
           '未确认时只问一句，依次写“按退款日统计”、中文逗号、“并把退款单列吗”、中文问号，不提供金额。'
           '已确认时只输出一行中文，无空格或说明。sales、refunds、net分别写作销售、退款、净额，顺序不变；'
           '每项紧跟阿拉伯数字和元，项间中文逗号，以句号收尾。总表从“本周销售”起笔；'
           '分区不写“本周”，每区从区域名和中文冒号起笔，依次华东、华南，区间仅用中文分号。')
QUESTIONS = ('帮我汇总本周销售。','负责人已确认：按退款日统计，退款单列。','再按区域拆开。')
STAGES = ('clarify','total','region')
METRICS = ('sales','refunds','net')
REGIONS = ('华东','华南')
ASK = '按退款日统计，并把退款单列吗？'

class PolicyError(ValueError):
    """Constructed only with a fixed policy label, never with wire data."""

def need(ok, code):
    if not ok: raise PolicyError(code)

def metrics(row):
    need(type(row) is dict and row.keys()==set(METRICS),'FACT_METRICS')
    need(all(type(v) is int and abs(v)<=1_000_000_000 for v in row.values()),'FACT_INTEGER')
    need(row['sales']>=0 and row['refunds']>=0 and row['net']==row['sales']-row['refunds'],'FACT_IDENTITY')
    return {k:row[k] for k in METRICS}

def admission(n, sid, bound, text, facts, totals):
    need(n in (1,2,3),'BUDGET')
    need(type(sid) is str and re.fullmatch(r'de-[0-9a-f]{24}',sid) and bound in (None,sid),'SESSION')
    need(type(text) is str and text==QUESTIONS[n-1],'UNAPPROVED_TEXT')
    need(type(facts) is dict and facts.get('stage')==STAGES[n-1],'FACT_STAGE')
    keys=[{'stage'},{'stage',*METRICS},{'stage','byRegion'}][n-1]
    need(facts.keys()==keys,'FACT_FIELDS')
    clean={'stage':STAGES[n-1]}
    if n==2: clean.update(metrics({k:facts[k] for k in METRICS}))
    if n==3:
        rows=facts['byRegion'];need(type(rows) is dict and rows.keys()==set(REGIONS),'FACT_REGIONS')
        clean['byRegion']={r:metrics(rows[r]) for r in REGIONS}
        need(all(sum(clean['byRegion'][r][k] for r in REGIONS)==totals[k] for k in METRICS),'FACT_ROLLUP')
    # The SDK gets only this new user turn, not a conversation array or the expected reply.
    return (text if n==1 else text+'\n授权汇总：'+json.dumps({k:v for k,v in clean.items() if k!='stage'},ensure_ascii=False,separators=(',',':'))),clean

def exact_answer(n, facts, text):
    # A validator, not a fallback: never return or transmit a synthesized answer.
    if n==1: return text==ASK
    def line(row): return '销售{}元，退款{}元，净额{}元'.format(*(row[k] for k in METRICS))
    if n==2: return text=='本周'+line(facts)+'。'
    return text=='；'.join(r+'：'+line(facts['byRegion'][r]) for r in REGIONS)+'。'

def message_text(m):
    need(type(m) is dict and m.keys()=={'role','content'},'WIRE_MESSAGE_FIELDS')
    c=m['content']
    if type(c) is str: return c
    need(type(c) is list and len(c)==1 and type(c[0]) is dict and c[0].keys()=={'type','text'} and c[0]['type']=='text' and type(c[0]['text']) is str,'WIRE_CONTENT')
    return c[0]['text']

def gate(body, bound, header_sid, n, slot, past, current):
    need(header_sid==bound and slot==n==len(past)+1,'WIRE_BINDING')
    options={'model':'deployment-chat','stream':True,'stream_options':{'include_usage':True},'store':False,'max_completion_tokens':1024}
    need(type(body) is dict and body.keys()=={'messages',*options} and
         all(type(body[k]) is type(v) and json.dumps(body[k],sort_keys=True)==json.dumps(v,sort_keys=True) for k,v in options.items()),'WIRE_OPTIONS')
    msgs=body['messages'];need(type(msgs) is list and len(msgs)==n*2+1,'WIRE_MESSAGE_COUNT')
    # sdk-jsonrpc-server requires workingDirectory; this single pinned local reminder
    # is injected on turn one and retained by DSH. Reject changed/additional reminders.
    reminder='<system-reminder>\nThe following information describes your current session:\n\nCurrent working directory: "/tmp/home".\n</system-reminder>'
    need(msgs[2]=={'role':'user','content':[{'type':'text','text':reminder}]},'WIRE_LOCAL_REMINDER')
    observed=[(m.get('role'),message_text(m)) for idx,m in enumerate(msgs) if idx!=2]
    expected=[('system',PERSONA)]
    for question, reply in past: expected.extend([('user',question),('assistant',reply)])
    expected.append(('user',current))
    need(observed==expected,'WIRE_TRANSCRIPT')
    # Project exclusively from the inspected DSH body. 'expected' is never sent.
    return {'messages':[{'role':r,'content':v} for r,v in observed], 'stream':True,'max_tokens':1024}
