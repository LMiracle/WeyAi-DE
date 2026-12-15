"""One local PG16 test, no shared Postgres/WSL service, Docker daemon, IM or network access."""
import hashlib,json,os,subprocess,sys,tempfile
from datetime import datetime,timezone
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];TEN=ROOT/'de-server/tenant';sys.path.insert(0,str(TEN))
from docker_departure_cleanup import checked_history_rows, Problem
SQL=ROOT/'de-im/retirement-fence/evidence/history_rows.sql'

def run():
    assert os.geteuid()!=0 and sys.platform=='linux'
    bins=Path(subprocess.check_output(['pg_config','--bindir'],text=True).strip()); version=subprocess.check_output([bins/'postgres','--version'],text=True).strip();assert ' 16.' in version
    files=[Path(__file__),SQL]+[TEN/(s+'.py') for s in ('docker_departure_cleanup','docker_departure_stop','docker_departure_inspection','docker_runtime_docker','store')]
    sha=lambda b:hashlib.sha256(b).hexdigest()
    inputs=lambda:{p.relative_to(ROOT).as_posix():sha(p.read_bytes()) for p in files}
    # DrvFs may be read-only to the test UID. Windows owns the durable claim and
    # appends the events; the guest may write only below its private tmpfs path.
    source=inputs();claim=Path(sys.argv[1]).resolve(strict=True);start=json.loads(claim.read_bytes());sig=claim.parent.name
    assert claim.name=='start.json' and claim.parent.parent==HERE/'pg-runs' and not (claim.parent/'result.json').exists()
    assert start['claim']==sig and start['version']==version and all(start['inputs'][k]==v for k,v in source.items())
    def now():return datetime.now(timezone.utc).isoformat()
    checks=[];stage='init';error=None;started=False;absent=False;stopped=False
    def passed(k):checks.append(k);print(json.dumps(dict(check=k,at=now())),flush=True)
    env={'PATH':str(bins)+':/usr/bin:/bin','LANG':'C.UTF-8','LC_ALL':'C.UTF-8','PGCLIENTENCODING':'UTF8'}
    def call(*args,sql=None):return subprocess.run(list(map(str,args)),input=sql,text=True,capture_output=True,timeout=40,env=env)
    def need(x,why):
        if not x:raise ValueError(why)
    tmp=tempfile.TemporaryDirectory(prefix='weyde-post-history-',dir='/dev/shm');p=Path(tmp.name);data=p/'data';sock=p/'s';sock.mkdir(mode=0o700);source_sql=SQL.read_text()
    def query(txt,user='seed'):
        r=call(bins/'psql','-XqAt','-v','ON_ERROR_STOP=1','-h',sock,'-U',user,'-d','postgres',sql=txt);need(r.returncode==0,'FIXTURE_SQL');return r.stdout.strip()
    def rows(room='dm',owner='owner',workspace='A'):
        out=query('BEGIN READ ONLY; PREPARE projection(text,text,text,text) AS '+source_sql+"\nEXECUTE projection('%s','%s','%s','sales'); COMMIT;"%(workspace,room,owner),'qa_read');return json.loads(out) if out else None
    body='设备😀'*100;reply='已收到';seed="""CREATE ROLE qa_read LOGIN NOSUPERUSER; CREATE TABLE conversations(company_id text, id text PRIMARY KEY,kind text); CREATE TABLE conversation_members(company_id text,conversation_id text,participant_id text); CREATE TABLE messages(id text PRIMARY KEY,sequence int,author_id text,kind text,body text,quoted_message_id text,conversation_id text);INSERT INTO conversations VALUES('A','dm','direct'),('A','empty','direct'),('A','dangling','direct'),('A','limit','direct'),('A','group','group'); INSERT INTO conversation_members SELECT 'A',id,v FROM conversations CROSS JOIN (VALUES('owner'),('sales')) s(v);INSERT INTO messages VALUES('q',1,'owner','text','%s',NULL,'dm'),('r',2,'sales','text','%s','q','dm'),('d',1,'sales','text','broken','q','dangling'); INSERT INTO messages SELECT 'lim'||x,x,'sales','text','x',NULL,'limit' FROM generate_series(1,2000) x; GRANT SELECT ON conversations,conversation_members,messages TO qa_read;"""%(body,reply)
    try:
        need(call(bins/'initdb','-D',data,'-U','seed','--auth-local=trust','--auth-host=reject','--encoding=UTF8','--no-locale').returncode==0,'INITDB')
        stage='start';need(call(bins/'pg_ctl','-D',data,'-o',"-h '' -k "+str(sock)+" -c unix_socket_permissions=0700 -c max_connections=10 -c shared_buffers=2MB -c log_statement=none",'-l',p/'pg.log','-w','start').returncode==0,'PG_START');started=True
        stage='setup';need(query('SHOW listen_addresses')=='','LISTEN');query(seed);need(query("SELECT current_user='qa_read' AND NOT has_table_privilege(current_user,'messages','insert,update,delete')",'qa_read')=='t','PRIVILEGES');passed('socket_only_cluster_separate_select_only_role')
        stage='long_quote';full=sha(body.encode());pre=sha(body[:240].encode());need(pre!=full,'DISTINCT_HASH');expected=[['q',1,'owner','text',full,None],['r',2,'sales','text',sha(reply.encode()),['q',1,'owner','text',pre]]];got=rows();need(got==expected,'PG_NATIVE_PREVIEW');need(checked_history_rows(got)['history_sha256']==sha(json.dumps(expected,separators=(',',':')).encode()),'DIGEST');passed('full_unicode_body_and_native_240_character_quote_match_independent_digest')
        stage='access';need(rows(owner='other') is None and rows(workspace='B') is None and rows(room='group') is None,'SCOPE');passed('wrong_member_workspace_and_non_direct_room_return_no_projection')
        stage='empty';need(rows(room='empty')==[] and rows(room='missing') is None,'EMPTY');passed('genuine_empty_room_distinguished_from_missing_room')
        stage='dangling';bad=rows(room='dangling');need(bad[0][-1][0]=='q','DANGLING_MASKED');
        try:checked_history_rows(bad)
        except Problem:pass
        else:raise ValueError('CROSS_ROOM_QUOTE_ACCEPTED')
        passed('cross_room_quote_not_silently_erased');stage='bounded';need(rows(room='limit') is None,'OVERFLOW');passed('2000_message_cap_refuses_no_truncated_transcript')
    except Exception as exc:error=str(exc) if type(exc) is ValueError and str(exc).isidentifier() else type(exc).__name__
    finally:
        if started or (data/'postmaster.pid').exists():
            stopped=call(bins/'pg_ctl','-D',data,'-m','fast','-w','stop').returncode==0
        if stopped or not (data/'postmaster.pid').exists():tmp.cleanup();absent=not p.exists()
        else:tmp._finalizer.detach()
        stable=source==inputs();rc=int(not(error is None and stopped and absent and stable));result=dict(at=now(),claim=sig,exit=rc,checks=checks,failed_stage=stage if error else None,error=error,private_db_stopped=stopped,private_directory_absent=absent,inputs_unchanged=stable,model_calls=0,cumora_calls=0,docker_calls=0);print(json.dumps(result),flush=True)
    return rc
if __name__=='__main__':raise SystemExit(run())
