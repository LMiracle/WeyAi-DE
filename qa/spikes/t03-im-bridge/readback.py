"""New psql connection; do not use the application's connection pool or its data."""
import json,re,subprocess as sp,sys
from pathlib import Path
mount=Path(sys.argv[1]);nonce=sys.argv[2]; assert re.fullmatch('[0-9a-f]{16}',nonce)
# The verified IDs come from the API side-effect / requester receipt on this private tmpfs.
ids=json.loads((mount/'home/ids.json').read_bytes()); assert set(ids)=={'dm','message','reply'}
assert all(isinstance(x,str) and re.fullmatch('[A-Za-z0-9_-]{1,128}',x) for x in ids.values())
args=['setpriv','--reuid=postgres','--regid=postgres','--clear-groups','/usr/lib/postgresql/16/bin/psql','-XAtq','-w','-h',str(mount/'socket'),'-p','35432','-d','t03_test','-v','ON_ERROR_STOP=1']
for key,val in {**ids,'nonce':nonce}.items(): args+=['-v',key+'='+val]
sql=Path(__file__).with_name('readback.sql'); res=sp.run(args+['-f',str(sql)],check=True,capture_output=True,timeout=10)
row=json.loads(res.stdout); expected={'request':1,'reply':1,'rows':2,'members':['A-requester','A-sales'],'sales_posts':1,'llm_calls':0,'agent_runs':0,'assigned':1}
assert row==expected
print('@sql_ok',flush=True)
print(json.dumps({'event':'verified','result':True,'conversation':ids['dm'],'answer_id':ids['reply'],'employee':'A-sales','sql_matched':True},separators=(',',':')),flush=True)
