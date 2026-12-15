"""Exact allowlist for the two synthetic inboxes; check the complete pre-projection request."""
import hashlib,json,re

def need(value,code):
 if not value:raise ValueError(code)

def bind(inputs):
 need(len(inputs)==2,'need_two_inputs')
 need({r['author'] for r in inputs}=={'A-manager','A-requester'},'principals')
 for k in ('conversation','message_id','text'):need(len({r[k] for r in inputs})==2,'duplicate_'+k)
 result={}
 for r in inputs:
  need(r['org_id']=='A' and r['employee']=='A-sales','deployment_binding')
  need(all(re.fullmatch('[A-Za-z0-9_-]{1,128}',r[k]) for k in ('conversation','message_id')),'invalid_id')
  need(re.fullmatch(r'Reply with only DE-[0-9a-f]{16}\.',r['text']),'unapproved_prompt')
  sid='de-'+hashlib.sha256(json.dumps([r['org_id'],r['employee'],r['conversation']]).encode()).hexdigest()[:24];result[sid]=r
 need(len(result)==2,'session_collision');return result

def inspect(table,sid,body):
 need(sid in table,'unknown_session');own=table[sid];other=next(v for k,v in table.items() if k!=sid);raw=json.dumps(body,ensure_ascii=False)
 foreign=other['text'].split('DE-')[1][:-1];need(foreign not in raw and other['message_id'] not in raw and other['conversation'] not in raw,'foreign_context_before_projection')
 msgs=body['messages'];need(body.get('stream') is True and body.get('model')=='deployment-chat' and not body.get('tools'),'unapproved_model_request');need(1<=len(msgs)<=5 and all(m.get('role') in ('user','system','developer') for m in msgs),'message_shape')
 def text(m):
  x=m['content'];return x if isinstance(x,str) else ''.join(i['text'] for i in x) if isinstance(x,list) and all(i.get('type')=='text' for i in x) else None
 values=[text(m) for m in msgs if m['role']=='user']; need(values.count(own['text'])==1,'own_input_missing');return next(v for v in values if v==own['text'])
