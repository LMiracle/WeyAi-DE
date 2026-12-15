import hashlib,json,re

def need(ok,code):
 if not ok:raise ValueError(code)
def ident(v):return type(v) is str and re.fullmatch('[A-Za-z0-9_-]{1,128}',v) is not None
def h(s):return hashlib.sha256(s.encode()).hexdigest()
def session(r):return 'de-'+h(json.dumps([r['org_id'],r['employee'],r['conversation']]))[:24]
def bind(mid,decision):
 need(mid.get('decision')=='clarify' and mid.get('sqlVerified') is True,'UNVERIFIED_CHECKPOINT');rows=mid['origins'];qs=mid['questions'];need(type(rows) is list and len(rows)==len(qs)==2 and {r['author'] for r in rows}=={'A-requester','A-peer'},'BAD_ORIGINS')
 ids=[x for r in rows for x in [r['message_id'],r['conversation']]]+[mid['managerDm'],mid['ambiguousId'],mid['clarifyId'],*qs];need(all(ident(v) for v in ids) and len(set(ids))==len(ids),'BAD_IDS');need(all(r['org_id']=='A' and r['employee']=='A-sales' and isinstance(r['text'],str) and 2<=len(r['text'])<=160 for r in rows),'BAD_IDENTITY');need(decision.get('action')=='resume' and ident(decision.get('decisionId')) and decision['decisionId'] not in ids,'NOT_SELECTED')
 found=[(r,q) for r,q in zip(rows,qs) if (q,r['conversation'],r['message_id'],r['author'])==(decision.get('questionId'),decision.get('originDm'),decision.get('originId'),decision.get('requesterId'))];need(len(found)==1,'REFERENCE_MISMATCH');r,q=found[0];other=next(x for x in rows if x!=r);return {'origin':r,'other':other,'sid':session(r),'question':q,'decision':decision['decisionId']}
