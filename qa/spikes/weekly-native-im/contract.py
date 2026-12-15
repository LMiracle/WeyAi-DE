"""Glue for the bounded QA discussion; identity envelopes are supplied by the authenticated IM driver."""
import hashlib,json,re,runpy
from pathlib import Path
W=Path(__file__).resolve().parent.parent/'weekly-dm';prior=runpy.run_path(str(W/'policy.py'))
FIRST='帮我汇总本周销售。'; ASK='按退款日统计，并把退款单列吗？'; CONFIRMED='负责人已确认：按退款日统计，退款单列。';FOLLOW='再按区域拆开。'
def need(ok,code):
 if not ok:raise ValueError(code)
def digest(s):return hashlib.sha256(s.encode()).hexdigest()
def canon(x):return json.dumps(x,ensure_ascii=False,separators=(',',':'),sort_keys=True)
def privacy(raw,hidden):
 data=canon(raw);need(all(x and x not in data for x in ['SYNTH-A-MANAGER-ONLY','SYNTH-B-DM-ONLY',*hidden]),'PRIVATE_CONTEXT')
class Bound:
 def __init__(self,a):
  def forbidden_read(*args):raise AssertionError('NO_HOST_READ')
  self.d=prior['Discussion'](a,forbidden_read);self.a=dict(a);self.manager=None;self.summary=None;self.sid=self.d.sid
 def confirm(self,m):
  summary=self.d.confirm(m);need(summary==CONFIRMED,'BAD_SUMMARY');self.manager=dict(m);self.summary=summary;return summary
 def follow(self,f):
  m=self.manager;prior['member'](f,'A-requester');need(m is not None and f['conversation']==self.a['conversation'] and f['message_id'] not in (m['message_id'],m['question_id'],self.a['message_id']) and f['text']==FOLLOW,'WRONG_FOLLOW');return f['text']
 def hidden(self):return [self.manager[k] for k in ('conversation','message_id','question_id')] if self.manager else []
def public_event(x):return {k:x[k] for k in ('org_id','employee','author','conversation','message_id')}
