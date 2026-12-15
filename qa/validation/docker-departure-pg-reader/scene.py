"""Independent disposable PostgreSQL case for the host reader. Never touches an existing database."""
import hashlib,json,os,pwd,re,subprocess as sp,sys,tempfile
from pathlib import Path
from unittest.mock import patch
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];TEN=ROOT/'de-server/tenant';sys.path[:0]=[str(TEN),str(HERE.parent/'docker-departure-cleanup')]
import docker_history_pg as adapter
import docker_departure_cleanup as clean
import docker_departure_baseline as baseline
import docker_departure_stop as stop
import test_cleanup as fixture

def run():
    assert os.name=='posix' and os.geteuid()!=0
    claim=Path(sys.argv[1]).resolve(strict=True);assert claim.name=='start.json' and claim.parent.parent==HERE/'runs' and not claim.with_name('result.json').exists()
    start=json.loads(claim.read_bytes());assert all(hashlib.sha256((ROOT/x).read_bytes()).hexdigest()==h for x,h in start['inputs'].items());bins=Path('/usr/lib/postgresql/16/bin');uid=pwd.getpwuid(os.geteuid()).pw_name;assert re.fullmatch('[a-z][a-z0-9_]*',uid)
    env={'PATH':str(bins)+':/usr/bin:/bin','LC_ALL':'C.UTF-8','LANG':'C.UTF-8','HOME':'/nonexistent','PGPASSFILE':'/dev/null'}
    def call(argv,data=None):return sp.run(argv,input=data,capture_output=True,timeout=35,env=env)
    def need(ok,code):
        if not ok:raise ValueError(code)
    debug=[];checks=[];stage='create_fixture';fault=None;started=stopped=False
    def passed(k):checks.append(k);print(json.dumps({'check':k}),flush=True)
    temp=tempfile.TemporaryDirectory(prefix='weyde-reader-',dir='/dev/shm');p=Path(temp.name);data=p/'data';sock=p/'s';sock.mkdir(mode=0o700);reader='qa_history_reader';other='qa_other';db='postgres'
    def sql(txt,login='seed',deny=False):
        proc=call([bins/'psql','-XqAtw','-v','ON_ERROR_STOP=1','-v','VERBOSITY=verbose','-h',sock,'-d',db,'-U',login],txt.encode());state=re.search(rb'(?:ERROR|FATAL):\s+([0-9A-Z]{5}):',proc.stderr)
        if deny:need(proc.returncode!=0 and state and state[1]==b'42501','EXPECTED_42501');return None
        need(proc.returncode==0,'SQL_'+(state[1].decode() if state else 'TRANSPORT'));return proc.stdout.decode().strip()
    try:
        need(call([bins/'initdb','-D',data,'-U','seed','--auth-local=peer','--auth-host=reject','--encoding=UTF8','--no-locale']).returncode==0,'INITDB')
        (data/'pg_hba.conf').write_text('local all all peer map=fixture\n');(data/'pg_ident.conf').write_text(''.join('fixture '+uid+' '+r+'\n' for r in ('seed',reader,other)))
        need(call([bins/'pg_ctl','-D',data,'-o',"-h '' -k "+str(sock)+" -c unix_socket_permissions=0700 -c shared_buffers=2MB -c max_connections=12",'-l',p/'server.log','-w','start']).returncode==0,'POSTGRES_START');started=True
        stage='provision_table_and_roles';sql("REVOKE ALL ON DATABASE postgres FROM PUBLIC; REVOKE ALL ON SCHEMA public FROM PUBLIC; CREATE ROLE de_history_projector NOLOGIN; CREATE ROLE qa_history_reader LOGIN; CREATE ROLE qa_other LOGIN; GRANT CONNECT ON DATABASE postgres TO qa_history_reader,qa_other; GRANT USAGE ON SCHEMA public TO de_history_projector; CREATE TABLE conversations(company_id text,id text PRIMARY KEY,kind text);CREATE TABLE conversation_members(company_id text,conversation_id text,participant_id text); CREATE TABLE messages(id text PRIMARY KEY,sequence integer,author_id text,kind text,body text,quoted_message_id text,conversation_id text);GRANT SELECT(company_id,id,kind) ON conversations TO de_history_projector;GRANT SELECT(company_id,conversation_id,participant_id) ON conversation_members TO de_history_projector; GRANT SELECT(id,sequence,author_id,kind,body,quoted_message_id,conversation_id) ON messages TO de_history_projector; INSERT INTO conversations VALUES('ws','room','direct'),('ws','sibling','direct');INSERT INTO conversation_members VALUES('ws','room','owner'),('ws','room','employee'),('ws','sibling','owner'),('ws','sibling','sibling-employee'); INSERT INTO messages VALUES('question',1,'owner','text','synthetic question',null,'room'),('answer',2,'employee','text','synthetic answer','question','room'),('private-sibling',1,'owner','text','SIBLING_PRIVATE_TEST',null,'sibling');")
        stage='install_projection';template=(ROOT/'de-im/retirement-fence/evidence/history_reader.sql.in').read_text();assert template.count('-- HISTORY_ROWS_SQL')==1;sql(template.replace('-- HISTORY_ROWS_SQL',(ROOT/'de-im/retirement-fence/evidence/history_rows.sql').read_text()));need(sql('SHOW listen_addresses')=='','TCP_LISTENER')
        f=fixture.Fixture(p/'not-a-cleanup-db'); scope={k:f.dep[k] for k in ('tenant','workspace','employee','room')}|dict(owner=f.grant['owner'],request_id=f.ticket['request_id'],grant_id=f.grant['grant_id'],snapshot_sha256=f.grant['snapshot_sha256']);realm=os.urandom(32).hex();oid=sql("SELECT oid::text FROM pg_database WHERE datname=current_database()");origin=dict(realm=realm,database=db,database_oid=oid,role=reader)
        def insert(role,sc):
            values=[realm,*[sc[k] for k in ('tenant','workspace','employee','room','owner','grant_id','request_id','snapshot_sha256')]];assert all(re.fullmatch('[A-Za-z0-9_.-]+',v) for v in values)
            return "INSERT INTO de_history.enrollment SELECT oid,rolname,"+','.join("'"+v+"'" for v in values)+" FROM pg_roles WHERE rolname='"+role+"';"
        sibling=scope|dict(room='sibling',employee='sibling-employee',request_id='4'*32,grant_id='5'*32);sql(insert(reader,scope)+insert(other,sibling)+'GRANT USAGE ON SCHEMA de_history TO qa_history_reader,qa_other;GRANT EXECUTE ON FUNCTION de_history.read_summary(text) TO qa_history_reader,qa_other;');passed('isolated_peer_authenticated_unix_socket_and_nologin_projector')
        stage='acl';
        for text in ('SELECT body FROM public.messages','SELECT * FROM de_history.enrollment',"SELECT de_history.rows_for_room('ws','sibling','owner','sibling-employee')","UPDATE de_history.enrollment SET room='sibling'",'SET ROLE de_history_projector'):sql(text,reader,deny=True)
        passed('database_denies_raw_body_mapping_lookup_write_and_direct_other_room_query')
        ident=lambda file:(file.stat().st_dev,file.stat().st_ino)
        def transport(role=reader,dp=None):return adapter.LocalPgTransport(socket_dir=sock,dir_pin=dp or ident(sock),socket_pin=ident(sock/'.s.PGSQL.5432'),server_os_user=uid,role=role,database=db,port=5432)
        counters=[];base=transport()
        def counted(n):
            counters.append(n)
            try:
                reply=base(n)
            except Exception:
                # Isolate socket/psql from query/schema failure. Emit only a fixed code
                # (SQLSTATE or category), never PostgreSQL DETAIL, rows, DSNs or payload.
                diagnostic=call([bins/'psql','-XqAtw','-v','ON_ERROR_STOP=1','-v','VERBOSITY=verbose','-h',sock,'-U',reader,'-d',db],
                    ("BEGIN READ ONLY; SET LOCAL search_path=pg_catalog; SELECT de_history.read_summary('"+n+"'); COMMIT;").encode())
                st=re.search(rb'(?:ERROR|FATAL):\s+([0-9A-Z]{5}):',diagnostic.stderr)
                debug.append('LOCAL_'+(st[1].decode() if st else 'SECOND_QUERY_OK' if diagnostic.returncode==0 else 'PSQL_TRANSPORT'));raise
            if type(reply) is not dict:debug.append('NO_ENROLLED_PROJECTION')
            else:
                keys={**scope,**origin,'challenge':n};debug.extend('MISMATCH_'+k for k,val in keys.items() if reply.get(k)!=val)
                if not isinstance(reply.get('rows'),list):debug.append('NO_SCOPED_ROWS')
            return reply
        obj=adapter.HistoryReader(scope,origin,counted);stage='before';b=obj.before();need(b['rows']==f.history_rows and 'SIBLING' not in json.dumps(b),'SCOPE_ROWS');otherread=adapter.HistoryReader(sibling,origin|dict(role=other),transport(other));need(otherread.before()['rows'][0][0]=='private-sibling','SIBLING_CONTROL');passed('two_distinct_reader_logins_only_receive_own_registered_room')
        stage='signed_retention';desk=p/'strict.sqlite';stop.provision_journal(desk,history_required=True);anchor=baseline.identity(desk);action=fixture.signed('ticket',f.ticket,fixture.ORIGIN);inspection=fixture.signed('ticket',f.ticket|dict(format='de-docker-retire-inspect/1'),fixture.ORIGIN);leaf=json.loads(f.fence_evidence);leaf.pop('pre_stop_history_sha256');leaf['format']='de-docker-cleanup-fence/1'
        with patch.object(clean.time,'time',return_value=fixture.NOW):
            def take():return fixture.raw(leaf),f.before_history,obj.before()
            handle=clean.retain_history_once(desk,identity_pin=anchor,action_frame=action,inspection_frame=inspection,trust=f.trust(),collect=take,window_valid=lambda:True)
            snap=lambda:baseline.read_pinned(desk,anchor,handle['scope'],handle['seal']);before,frozen=snap();need(before==f.before_history and frozen==f.fence_evidence,'FROZEN_RAW');passed('real_scoped_sql_fills_signed_pre_stop_capture_and_durable_baseline')
            bound=obj.for_lease(lease_id=f.lease_id,native_fence_sha256=f.proof['native_fence_sha256']);tags=[]
            class Held:
                def frozen_history(self):return snap()[0]
                def read_history(self,source,ctx):
                    tags.append(source)
                    if source=='member':return ctx|dict(source='member',rows=f.history_rows) # not a live member HTTP read
                    return bound(source,ctx)
            pin=json.loads(frozen)['pre_stop_history_sha256'];clean.history_match(Held(),pin,f.ticket,f.grant,f.proof,f.lease_id,lambda:None);need(tags==['member','sql'] and len(set(counters))==len(counters)==3,'FRESH_SQL');passed('same_request_post_native_contract_reads_fresh_db_member_is_inert')
            stage='database_drift';sql("UPDATE messages SET body='changed synthetic text' WHERE id='answer'");
            try:clean.history_match(Held(),pin,f.ticket,f.grant,f.proof,f.lease_id,lambda:None)
            except clean.Problem as e:need(e.code==clean.HISTORY,'DRIFT_REASON')
            else:raise ValueError('DRIFT_NOT_REFUSED')
            passed('changed_target_content_rejected_against_original_seal_without_stop')
        stage='wrong_origin';
        for src,org in [(base,origin|dict(realm='0'*64)),(transport(dp=(0,1)),origin),(transport(other),origin)]:
            try:adapter.HistoryReader(scope,org,src).before()
            except adapter.Problem as exc:need(exc.code==adapter.CODE,'DENIAL_CODE')
            else:raise ValueError('WRONG_SOURCE_ACCEPTED')
        passed('wrong_db_realm_socket_identity_or_database_login_not_accepted')
        need(sql("SELECT count(*)=0 FROM de_history.enrollment e JOIN pg_roles r ON e.login_oid=r.oid WHERE r.rolsuper")=='t','ROLE');passed('readers_not_privileged_and_no_employee_actuator_invoked')
    except Exception as exc:fault=str(exc) if type(exc) is ValueError and re.fullmatch('[A-Z0-9_]{1,80}',str(exc)) else exc.code if type(exc) is adapter.Problem else type(exc).__name__
    finally:
        if started or (data/'postmaster.pid').exists():stopped=call([bins/'pg_ctl','-D',data,'-m','fast','-w','stop']).returncode==0
        if stopped or not (data/'postmaster.pid').exists():temp.cleanup()
        else:temp._finalizer.detach()
        absent=not p.exists();rc=0 if not fault and stopped and absent else 1;print(json.dumps(dict(claim=claim.parent.name,diagnostic_codes=debug,exit=rc,checks=checks,first_blocker=stage if fault else None,code=fault,owned_pg_stopped=stopped,owned_tmpfs_absent=absent,real_im_calls=0,docker_calls=0,stop_dispatches=0)));return rc
if __name__=='__main__':raise SystemExit(run())
