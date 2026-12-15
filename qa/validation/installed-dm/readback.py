import json,re,subprocess as sp,sys
from pathlib import Path
m=Path(sys.argv[1]); v=json.loads((m/'home/pilot-ids.json').read_bytes()); assert re.fullmatch(r'[a-zA-Z0-9_-]{1,128}',v['computer']);pg=['setpriv','--reuid=postgres','--regid=postgres','--clear-groups','/usr/lib/postgresql/16/bin/psql','-XAtq','-w','-h',str(m/'s'),'-p','35432','-d','t03_test','-v','ON_ERROR_STOP=1','-v','device='+v['computer']]
sql="""BEGIN READ ONLY; SELECT json_build_object('assignment',(SELECT json_agg(json_build_object('tenant',p.company_id,'employee',p.id,'computer',c.id,'host',c.name)) FROM participants p JOIN computers c ON (c.company_id,c.id)=(p.company_id,p.computer_id) WHERE p.company_id='A' AND p.kind='agent' AND p.departed_at IS NULL AND c.id=:'device' AND c.revoked_at IS NULL),'runs',(SELECT count(*) FROM agent_runs),'llm',(SELECT count(*) FROM llm_calls),'rows',COALESCE((SELECT json_agg(json_build_object('id',id,'room',conversation_id,'author',author_id,'body',body,'quote',quoted_message_id) ORDER BY sequence) FROM messages WHERE company_id='A'),'[]'::json));COMMIT;"""
r=json.loads(sp.run(pg,input=sql.encode(),capture_output=True,timeout=10,check=True).stdout);assert r['assignment']==[dict(tenant='A',employee='A-sales',computer=v['computer'],host='A-test-linux')] and r['runs']==r['llm']==0
if v['mode']=='identity':assert r['rows']==[]
else:
 n=sys.argv[2];a=int(n[:3],16)+10;b=int(n[3:6],16)+20;assert r['rows']==[dict(id=v['origin'],room=v['dm'],author='A-requester',body=f'请汇总两笔合成金额：{a}元和{b}元，只返回合计。',quote=None),dict(id=v['reply'],room=v['dm'],author='A-sales',body=f'合计{a+b}元。',quote=v['origin'])]
print(json.dumps(dict(event='sql',**r)),flush=True)
