# Independent observer after both employees have exited, prior to namespace teardown.
import json,sqlite3,subprocess,sys
from pathlib import Path
m=Path(sys.argv[1]); home=m/'home'
sql="""BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SELECT json_build_object('rows',(SELECT json_agg(json_build_object('id',id,'room',conversation_id,'author',author_id,'body',body,'quote',quoted_message_id) ORDER BY sequence) FROM messages WHERE company_id='A'), 'active',(SELECT json_agg(user_id ORDER BY user_id) FROM company_members WHERE company_id='A'), 'departed',(SELECT departed_at IS NOT NULL FROM participants WHERE company_id='A' AND id='A-manager'), 'runs',(SELECT count(*) FROM agent_runs), 'model',(SELECT count(*) FROM llm_calls)); COMMIT;"""
args=['setpriv','--reuid=postgres','--regid=postgres','--clear-groups','/usr/lib/postgresql/16/bin/psql','-XAtq','-w','-h',str(m/'socket'),'-p','35432','-d','t03_test','-v','ON_ERROR_STOP=1']
pg=json.loads(subprocess.run(args,input=sql.encode(),capture_output=True,check=True,timeout=10).stdout)
with sqlite3.connect((home/'recovery.db').as_uri()+'?mode=ro',uri=True) as db:
    states=[dict(key=json.loads(k),state=s,draft=d,reply_id=r) for k,s,d,r in db.execute('SELECT k,state,draft,reply_id FROM dm_receipts ORDER BY k')]
ops=[json.loads(line) for line in (home/'ops.jsonl').read_bytes().splitlines()];print(json.dumps(dict(event='independent',pg=pg,states=states,ops=ops)),flush=True)
