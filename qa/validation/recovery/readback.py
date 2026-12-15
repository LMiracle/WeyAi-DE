"""Independent post-exit observation of test-only Postgres, durable receipts and tool audit."""
import collections,json,sqlite3,subprocess as sp,sys
from pathlib import Path
m=Path(sys.argv[1]); home=m/'home'; v=json.loads((home/'verified-human.json').read_bytes()); ids=v['origins']; assert len(set(ids))==3
args=['setpriv','--reuid=postgres','--regid=postgres','--clear-groups','/usr/lib/postgresql/16/bin/psql','-XAtq','-w','-h',str(m/'socket'),'-p','35432','-d','t03_test','-v','ON_ERROR_STOP=1']
def q(sql):return json.loads(sp.check_output(args+['-c',sql],timeout=8))
rows=q("SELECT json_agg(json_build_object('id',id,'author',author_id,'quote',quoted_message_id,'body',body) ORDER BY sequence) FROM messages WHERE company_id='A' AND conversation_id=(SELECT id FROM conversations WHERE kind='direct' AND id IN (SELECT conversation_id FROM messages WHERE author_id='A-requester') LIMIT 1)")
assert rows==v['rows']; counts=q("SELECT json_build_array((SELECT count(*) FROM messages),(SELECT count(*) FROM agent_runs),(SELECT count(*) FROM llm_calls))");assert counts==[5,0,0]
with sqlite3.connect((home/'recovery.db').as_uri()+'?mode=ro',uri=True) as db:
 states={json.loads(k)[3]:[s,r] for k,s,r in db.execute('select k,state,reply_id from dm_receipts where draft is null')};assert states=={ids[0]:['sent',v['answers'][0]],ids[1]:['sent',v['answers'][1]],ids[2]:['effect_unknown',None]}
seq=[json.loads(s) for s in (home/'audit.ndjson').read_bytes().splitlines()];byid={i:dict(collections.Counter(k for k,j in seq if j==i)) for i in ids};assert set(j for k,j in seq)==set(ids)
for n,i in enumerate(ids):
 a=byid[i];assert a['tool-enter']==a['complete']==1 and a['data-read']==2 and a.get('post',0)==int(n<2) and a.get('reconcile',0)==int(n==0)
print(json.dumps(dict(event='independent-readback',sqlRows=rows,sqlCounts=counts,storedStates=states,toolAudit=byid),ensure_ascii=True),flush=True)
