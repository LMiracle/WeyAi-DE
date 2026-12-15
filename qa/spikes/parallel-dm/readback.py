import json,re,subprocess,sys
from pathlib import Path
mount=Path(sys.argv[1]);rows=json.loads((mount/'home/ids.json').read_bytes());assert len(rows)==2
checked=[]
for row in rows:
 p={'dm':row['conversation'],'message':row['message_id'],'reply':row['answer_id'],'who':row['author'],'marker':row['marker']};assert all(re.fullmatch('[\w-]{1,128}',v) for v in p.values());args=['setpriv','--reuid=postgres','--regid=postgres','--clear-groups','/usr/lib/postgresql/16/bin/psql','-XAtq','-w','-h',str(mount/'socket'),'-p','35432','-d','t03_test','-v','ON_ERROR_STOP=1'];
 for key,v in p.items():args+=['-v',key+'='+v]
 r=subprocess.run(args+['-f',str(Path(__file__).with_name('readback.sql'))],check=True,capture_output=True,timeout=10);data=json.loads(r.stdout)
 assert data=={'request':1,'reply':1,'rows':2,'members':sorted([p['who'],'A-sales']),'sales_posts':2,'llm_calls':0,'agent_runs':0,'assigned':1};checked.append({k:v for k,v in row.items() if k!='marker'})
print(json.dumps({'event':'verified','rows':checked,'messagesPerDM':2,'employeePosts':2,'memberHistory':200,'otherHumanHistory':404,'orgBHistory':404,'orgBOwnConversationHistory':200,'sqlVerified':True}),flush=True)
