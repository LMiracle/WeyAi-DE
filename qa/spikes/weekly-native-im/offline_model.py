"""Fully scripted test model (JSON over local stdio). No files, sockets, deployment config or oracle."""
import json,secrets,sys
FIRST='帮我汇总本周销售。'; DEC='负责人已确认：按退款日统计，退款单列。'; FOLLOW='再按区域拆开。';ASK='按退款日统计，并把退款单列吗？'
def line(x):
 assert set(x)=={'sales','refunds','net'} and all(type(v) is int for v in x.values()) and x['net']==x['sales']-x['refunds'];return '销售%d元，退款%d元，净额%d元'%(x['sales'],x['refunds'],x['net'])
def answer(w):
 assert len(w['tools'])==1 and set(w)=={'tools','messages'};tool=w['tools'][0]['function']['name'];assert tool=='read_weekly_sales';m=w['messages'];last=m[-1];qs=[v['content'] for v in m if v['role']=='user'];expected=[FIRST,DEC,FOLLOW];assert qs==expected[:len(qs)] and 1<=len(qs)<=3
 if last['role']=='user':
  q=last['content']
  if q==FIRST:return {'delta':{'content':ASK},'finish':'stop'}
  assert any(s.get('role')=='assistant' and s.get('content')==ASK for s in m); view='region' if q==FOLLOW else 'total';
  if q==FOLLOW:assert any(s['role']=='tool' for s in m)
  args=json.dumps({'dataset':'weekly-sales','view':view},separators=(',',':'));return {'delta':{'tool_calls':[{'index':0,'id':'call_'+secrets.token_hex(10),'type':'function','function':{'name':tool,'arguments':args}}]},'finish':'tool_calls'}
 assert last['role']=='tool' and qs[-1] in (DEC,FOLLOW);call=m[-2]['tool_calls'][0];assert call['id']==last['tool_call_id'] and call['function']['name']==tool
 obj=json.loads(last['content']);view=json.loads(call['function']['arguments'])['view']
 if view=='total':s='本周'+line(obj)+'。'
 else:
  assert set(obj)=={'华东','华南'};s='；'.join(k+'：'+line(obj[k]) for k in sorted(obj))+'。'
 return {'delta':{'content':s},'finish':'stop'}
for raw in sys.stdin.buffer:
 try:
  assert len(raw)<=120000;print(json.dumps(answer(json.loads(raw)),ensure_ascii=True),flush=True)
 except Exception:print('{"failure":"LOCAL_PEER_REJECTED"}',flush=True);sys.exit(1)
