"""Closed scripted model; receives one synthetic conversation and native aggregate from stdio only."""
import json,secrets,sys

def metric(v):
 assert set(v)=={'sales','refunds','net'} and all(type(n) is int for n in v.values()) and v['net']==v['sales']-v['refunds'];return '销售%d元，退款%d元，净额%d元'%(v['sales'],v['refunds'],v['net'])
def reply(obj):
 msgs=obj['messages'];tool,=obj['tools'];assert tool['function']['name']=='read_weekly_sales';q=msgs[0]['content'];kind='region' if any(w in q for w in ('区域','分区','地区')) else 'total';need=(len(msgs)==1)
 if need:
  call={'index':0,'id':'call_'+secrets.token_hex(12),'type':'function','function':{'name':'read_weekly_sales','arguments':json.dumps({'dataset':'weekly-sales','view':kind},separators=(',',':'))}};return [{'tool_calls':[call]},'tool_calls']
 assert len(msgs)==3 and msgs[-1]['role']=='tool' and msgs[-1]['tool_call_id']==msgs[-2]['tool_calls'][0]['id'];v=json.loads(msgs[-1]['content']);answer='本周'+metric(v)+'。' if kind=='total' else '；'.join(k+'：'+metric(v[k]) for k in sorted(v))+'。';return [{'content':answer},'stop']
for raw in sys.stdin.buffer:
 try:assert len(raw)<32000;print(json.dumps(reply(json.loads(raw)),ensure_ascii=True),flush=True)
 except Exception:print('null',flush=True);sys.exit(1)
