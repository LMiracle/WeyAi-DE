"""Independent post-commit snapshots. Never read the device token or inherit a user's DB config."""
import base64
import json
from pathlib import Path
import sqlite3
import subprocess as sp
import sys

SQL="""BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SELECT json_build_object('backend',pg_backend_pid(),'at',clock_timestamp(),'total',(SELECT count(*) FROM messages),'runs',(SELECT count(*) FROM agent_runs),'llm',(SELECT count(*) FROM llm_calls),'rows',(SELECT json_agg(json_build_object('dm',conversation_id,'id',id,'author',author_id,'body',body,'quote',quoted_message_id) ORDER BY sequence) FROM messages WHERE company_id='A' AND kind='text')); COMMIT;"""

def observe(m,cmd):
    # Give the app only the original fd3 report lane; service logs (may contain test tokens) are discarded.
    p=sp.Popen(['/bin/bash','--noprofile','--norc','-c','exec 3>&1; exec "$@" >/dev/null 2>/dev/null','qa',*cmd],stdout=sp.PIPE)
    for raw in p.stdout:
        if raw.startswith(b'@'):
            print(raw.decode('ascii').strip(),flush=True);continue
        assert len(raw)<65536
        x=json.loads(raw)
        if x['event'] in ('before-exit','after-exit','reconciled'):
            pg=['setpriv','--reuid=postgres','--regid=postgres','--clear-groups','/usr/lib/postgresql/16/bin/psql','-XAtq','-w','-h',str(m/'s'),'-p','35432','-d','t03_test','-v','ON_ERROR_STOP=1']
            x['sql']=json.loads(sp.run(pg,input=SQL.encode(),capture_output=True,check=True,timeout=10).stdout)
            with sqlite3.connect((m/'home/recovery.db').as_uri()+'?mode=ro',uri=True) as db:
                x['sqlite']=[dict(key=json.loads(k),state=s,draft=d,replyId=r) for k,s,d,r in db.execute('SELECT k,state,draft,reply_id FROM dm_receipts ORDER BY k')]
                assert db.execute("SELECT name FROM sqlite_schema WHERE type='table'").fetchall()==[('dm_receipts',)]
                with sqlite3.connect(':memory:') as snapshot:
                    db.backup(snapshot);x['snapshotB64']=base64.b64encode(snapshot.serialize()).decode('ascii')
            x['operations']=[json.loads(line) for line in (m/'home/operations.ndjson').read_bytes().splitlines()]
        print(json.dumps(x,ensure_ascii=True),flush=True)
    return p.wait(timeout=12)

if __name__=='__main__':
    try: sys.exit(observe(Path(sys.argv[1]),sys.argv[2:]))
    except Exception as e:
        print(json.dumps({'event':'failure','stage':'observer','type':type(e).__name__}),flush=True);sys.exit(2)
