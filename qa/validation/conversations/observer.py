"""Observe actual committed rows after each action using fresh local read-only PG connections."""
import json,sys,re,subprocess as sp
from pathlib import Path
SQL="""BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SELECT jsonb_build_object('at',clock_timestamp(),'pid',pg_backend_pid(),'rows',(SELECT coalesce(jsonb_agg(jsonb_build_object('tenant',company_id,'dm',conversation_id,'id',id,'author',author_id,'quote',quoted_message_id,'bodySha',encode(sha256(convert_to(body,'UTF8')),'hex'),'attachments',jsonb_array_length(coalesce(attachments,'[]'::jsonb))) ORDER BY created_at,id),'[]'::jsonb) FROM messages WHERE kind='text'), 'oldDeparted',(SELECT departed_at IS NOT NULL FROM participants WHERE id='A-old' AND company_id='A'),'oldMembership',(SELECT count(*) FROM company_members WHERE user_id='A-old' AND company_id='A'),'agentRuns',(SELECT count(*) FROM agent_runs),'modelCalls',(SELECT count(*) FROM llm_calls));COMMIT;"""
def emit(x):print(json.dumps(x,ensure_ascii=True,separators=(',',':')),flush=True)
def main():
 mount=Path(sys.argv[1]);nonce=sys.argv[2];assert mount.name=='ns-'+nonce and re.fullmatch('[0-9a-f]{16}',nonce)
 # Capture only inside this run's tmpfs; never export the log, its lines, or the secret values.
 hostlog=mount/'admin/host.log';hostlog.touch(mode=0o600,exist_ok=False)
 p=sp.Popen(['/bin/bash','--noprofile','--norc','-c','exec 3>&1; dst=$1; shift; exec "$@" >"$dst" 2>&1','v13',str(hostlog),*sys.argv[4:]],stdout=sp.PIPE,stderr=sp.DEVNULL)
 for raw in p.stdout:
  if raw==b'@host_setup_failed\n':raise ValueError('host_setup_failed')
  assert len(raw)<64000;x=json.loads(raw);stage=x['event'];
  if stage=='failure':emit(x);return 2
  if stage in ('isolation','mid','selected','handoff','final'):
   res=sp.run(['setpriv','--reuid=postgres','--regid=postgres','--clear-groups','/usr/lib/postgresql/16/bin/psql','-XAtq','-w','-h',str(mount/'socket'),'-p','35432','-d','t03_test','-v','ON_ERROR_STOP=1'],input=SQL.encode(),capture_output=True,timeout=12);assert res.returncode==0;sql=json.loads(res.stdout);assert sql['agentRuns']==sql['modelCalls']==0;rows=sql['rows'];
   if stage=='isolation':
    assert not any(r['dm']==x['noSend'] for r in rows);assert all(any((r['dm'],r['id'],r['author'],r['attachments'])==(v['dm'],v['message'],who,1) for r in rows) for who,v in x['items'].items())
   if stage in ('mid','selected','handoff','final'):assert sql['oldDeparted'] is True and sql['oldMembership']==0
   if stage=='mid':assert not any(r['author']=='A-sales' and r['dm'] in (x['dm']['A-requester'],x['dm']['A-peer'],x['group']) for r in rows)
   if stage=='final':
    import os
    from urllib.parse import urlparse
    # These two credentials were generated inside the isolated test namespace. Never consult a user key.
    needles=[os.environ['AGENT_RUNTIME_SECRET'].encode(),urlparse(os.environ['DATABASE_URL']).password.encode()];assert all(re.fullmatch(b'[a-f0-9]{64,80}',v) for v in needles) and needles[0]!=needles[1]
    cmd=res.args;spool=sp.run(cmd,input=b'SELECT jsonb_agg(jsonb_build_array(body,attachment,attachments)) FROM messages;',capture_output=True,timeout=12);assert spool.returncode==0
    blobs={'committedMessagePayloads':spool.stdout,'serviceStdoutStderr':hostlog.read_bytes(),'postgresLog':(mount/'pg/pg.log').read_bytes(),'redisLog':(mount/'home/redis.log').read_bytes()};assert all(0<len(v)<8_000_000 for v in blobs.values());hits={k:sum(n in v for n in needles) for k,v in blobs.items()};assert not any(hits.values()) and all(sum(n in v+n for n in needles)==2 for v in blobs.values());x['credentialScan']={'knownRunLocalSecrets':2,'matchCounts':hits,'bytes':{k:len(v) for k,v in blobs.items()},'controlDetected':True,'scope':'literal exact-match, at final SQL checkpoint; no user secrets read'}
   x.update(sql=sql,sqlVerified=True,namespace=mount.name)
  emit(x)
 return p.wait(timeout=15)
if __name__=='__main__':
 try:sys.exit(main())
 except Exception as e:emit({'event':'failure','code':'observer_'+type(e).__name__});sys.exit(2)
