"""QA deployment for one employee; takes only authenticated IM envelopes, not user claims."""
import hashlib,json,re

def need(ok,code):
 if not ok:raise ValueError(code)

def ident(v):return isinstance(v,str) and re.fullmatch(r'[A-Za-z0-9_-]{1,128}',v) is not None

def member(r,actor):
 need(isinstance(r,dict) and (r.get('org_id'),r.get('employee'),r.get('author'))==('A','A-sales',actor),'DENIED_PRINCIPAL');need(all(ident(r.get(k)) for k in ('conversation','message_id')),'BAD_REFERENCE')

class Discussion:
 def __init__(self,r,reader):
  member(r,'A-requester');need(r['text']=='帮我汇总本周销售。','UNEXPECTED_PROMPT');self.root=dict(r);self.read=reader;self.confirmed=False;self.total_read=False;self.audits=[]
  self.sid='de-'+hashlib.sha256(json.dumps([r['org_id'],r['employee'],r['conversation']]).encode()).hexdigest()[:24]
 def confirm(self,m):
  member(m,'A-manager');need(not self.confirmed and m['conversation']!=self.root['conversation'],'NOT_MANAGER_DM');q=m.get('question_id');need(ident(q) and m.get('reply_to')==q and len({q,m['message_id'],self.root['message_id']})==3,'AMBIGUOUS_CONFIRMATION');need(isinstance(m['text'],str) and re.fullmatch(r'是，按退款日，单列退款。\s*SYNTH-A-MANAGER-ONLY',m['text']),'UNAPPROVED_DECISION');self.confirmed=True;return '负责人已确认：按退款日统计，退款单列。'
 def facts(self,event,stage):
  member(event,'A-requester');need(self.confirmed and event['conversation']==self.root['conversation'],'NOT_AUTHORIZED');need(stage in ('total','region'),'DENIED_RESOURCE')
  if stage=='total':need(event['message_id']==self.root['message_id'] and event['text']==self.root['text'],'ORIGIN_MISMATCH')
  else:need(self.total_read and event['message_id']!=self.root['message_id'] and event['text']=='再按区域拆开。','NOT_ORIGINAL_FOLLOWUP')
  payload,audit=self.read(stage);self.audits.append({'stage':stage,'org_id':'A','employee':'A-sales','conversation':event['conversation'],'message_id':event['message_id'],'read':audit});self.total_read=True;return dict(stage=stage,**payload) if stage=='total' else {'stage':stage,'byRegion':payload}

def check_answer(text,facts):
 st=facts['stage'];need(isinstance(text,str),'MISSING_OUTPUT')
 def series(x):return '销售%d元，退款%d元，净额%d元'%(x['sales'],x['refunds'],x['net'])
 if st=='clarify':expected='按退款日统计，并把退款单列吗？'
 elif st=='total':expected='本周'+series(facts)+'。'
 elif st=='region':expected='；'.join(reg+'：'+series(facts['byRegion'][reg]) for reg in sorted(facts['byRegion']))+'。'
 else:raise ValueError('DENIED_SHAPE')
 need(text==expected,'UNAPPROVED_OUTPUT');return text
