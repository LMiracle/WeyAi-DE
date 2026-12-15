"""One isolated database trial. Never connects to a user DSN or installs on any running database."""
from datetime import datetime, timezone
from pathlib import Path
import hashlib,json,os,re,secrets,subprocess,sys,time
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];SQL=ROOT/'de-im/retirement-fence/guard.sql'
IMAGE='sha256:e06b554e40ed2bc91abea636478ab760911b5d1d8ad10d9335019a4bedd3510e';DOCKER=['docker','--context','desktop-linux'];PG='/usr/lib/postgresql/16/bin/';LABEL='qa.weyai.de.writer-fence';WS='A';RID='a'*32;GID='b'*32
SCOPE='Fresh disposable PostgreSQL 16 process in isolated Docker. Native table subset, no Cumora service, stop, real token, IM deletion, model or customer DB.'
def ck(x,code):
    if not x:raise RuntimeError(code)
def now():return datetime.now(timezone.utc).isoformat(timespec='milliseconds')
def sha(b):return hashlib.sha256(b).hexdigest()
def record(p,o):
    with p.open('x',encoding='utf8') as f:json.dump(o,f,indent=2);f.flush();os.fsync(f.fileno())
def cli(args,*,data=None,timeout=25):
    p=subprocess.run(DOCKER+list(args),input=data,capture_output=True,timeout=timeout);ck(p.returncode==0,'DOCKER_'+args[0].upper());return p.stdout.decode().strip()
BASELINE='''CREATE ROLE app_writer LOGIN; CREATE ROLE de_retire_worker LOGIN; CREATE ROLE lease_owner LOGIN;
CREATE TABLE public.participants(company_id text NOT NULL,id text NOT NULL,kind text,computer_id text,status text,status_updated_at timestamptz,departed_at timestamptz,primary key(company_id,id));
CREATE TABLE public.computers(company_id text NOT NULL,id text NOT NULL,kind text,status text,last_seen_at timestamptz,credential_hash text,revoked_at timestamptz,primary key(company_id,id));
CREATE TABLE public.conversations(company_id text NOT NULL,id text NOT NULL,kind text,title text,primary key(company_id,id));
CREATE TABLE public.conversation_members(company_id text NOT NULL,conversation_id text,participant_id text);
CREATE TABLE public.messages(company_id text NOT NULL,id text NOT NULL,conversation_id text,body text,quoted_message_id text,primary key(company_id,id));
INSERT INTO participants VALUES ('A','sales','agent','dev','online',now(),null),('A','finance','agent','fdev','online',now(),null),('A','owner','human',null,'online',now(),null),('B','sales','agent','bdev','online',now(),null);
INSERT INTO computers VALUES ('A','dev','local','online',now(),'inert',null),('A','fdev','local','online',now(),'inert',null),('B','bdev','local','online',now(),'inert',null);
INSERT INTO conversations VALUES('A','dm','direct','DM'),('A','team','group','Team'),('B','other','direct','Other');INSERT INTO conversation_members VALUES('A','dm','sales'),('A','dm','owner');INSERT INTO messages VALUES('A','m1','dm','synthetic',NULL),('A','m2','dm','answer','m1');
GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA public TO app_writer;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO de_retire_worker;
GRANT UPDATE(revoked_at,credential_hash,status) ON computers TO de_retire_worker;
GRANT UPDATE(departed_at,status,status_updated_at) ON participants TO de_retire_worker;'''

def run():
    specs={p.relative_to(ROOT).as_posix():sha(p.read_bytes()) if p.is_file() else None for p in (Path(__file__),SQL)};sig=sha(json.dumps([specs,IMAGE,SCOPE],sort_keys=True).encode());d=HERE/'runs'/sig;d.parent.mkdir(parents=True,exist_ok=True)
    try:d.mkdir()
    except FileExistsError:print('NO_REPLAY '+sig);return 3
    token=secrets.token_hex(10);name='weyde-qa-writer-'+token;cid=None;created=False;items=[];safe=False;stage='host-preflight';why=None;cleanup=False;ps=None
    def step(n,fn):
        nonlocal stage
        stage=n;r={'case':n,'at':now()};idx=len(items);record(d/('start-%02d.json'%idx),r)
        try:fn();r['status']='PASS'
        except BaseException as e:r['status']='FAIL';r['reason']=str(e) if isinstance(e,RuntimeError) else type(e).__name__;raise
        finally:items.append(r);record(d/('case-%02d.json'%idx),r)
    record(d/'start.json',dict(sig=sig,command='py -3 -IB -X utf8 qa/validation/docker-departure-writer-fence/run.py',at=now(),inputs=specs,image=IMAGE,scope=SCOPE))
    def members():return cli(['container','ls','-aq','--no-trunc','--filter','label='+LABEL+'='+token]).split()
    def owned(i):return json.loads(cli(['container','inspect','--format','[{{json .Id}},{{json .Name}},{{json .Image}},{{json (index .Config.Labels "'+LABEL+'")}},{{json .HostConfig.NetworkMode}}]',i]))==[i,'/'+name,IMAGE,token,'none']
    def wire(user='pgadmin'):
        return DOCKER+['exec','-i','--user','11001:11001',cid,PG+'psql','-XqAt','-v','ON_ERROR_STOP=1','-v','VERBOSITY=sqlstate','-h','/work','-U',user,'-d','postgres']
    def sql(q,user='pgadmin',error=None):
        p=subprocess.run(wire(user),input=(q+'\n').encode(),capture_output=True,timeout=12);s=p.stderr.decode(errors='replace');m=re.findall(r'\b(?:[0-9][A-Z0-9]{4}|P[0-9]{4})\b',s);state=m[-1] if m else 'NONE'
        if error:ck(p.returncode!=0 and state in error,'EXPECTED_'+str(error)+'_GOT_'+state);return state
        ck(p.returncode==0,'SQL_'+state);return p.stdout.decode().strip()
    def history():return sql("SELECT id||':'||body||':'||coalesce(quoted_message_id,'-') FROM public.messages WHERE company_id='A' AND conversation_id='dm' ORDER BY id")
    lease=f"SELECT de_guard.acquire('A','sales','dev','dm','{RID}','{GID}');"
    auth=f"BEGIN; SET LOCAL de_retire.request_id='{RID}'; SET LOCAL de_retire.grant_id='{GID}'; "
    mutation="UPDATE public.computers SET status='offline',credential_hash=NULL,revoked_at=now() WHERE company_id='A' AND id='dev';"
    try:
        ck(cli(['context','inspect','desktop-linux','--format','{{.Endpoints.docker.Host}}'])=='npipe:////./pipe/dockerDesktopLinuxEngine','NOT_LOCAL');ck(cli(['image','inspect','--format','{{.Id}} {{.Os}} {{.Architecture}}',IMAGE])==IMAGE+' linux amd64','IMAGE');ck(not members(),'LABEL_COLLISION');safe=True;stage='create_fixture';script='set -eu; P=/usr/lib/postgresql/16/bin; "$P/initdb" -D /work/data -U pgadmin --auth-local=trust --auth-host=scram-sha-256 --encoding=UTF8 --no-locale >/dev/null; exec "$P/postgres" -D /work/data -h "" -k /work -c unix_socket_permissions=0700'
        cid=cli(['container','create','--name',name,'--label',LABEL+'='+token,'--pull=never','--network=none','--read-only','--cap-drop=ALL','--security-opt=no-new-privileges:true','--no-healthcheck','--log-driver=none','--user=11001:11001','--tmpfs','/work:uid=11001,gid=11001,mode=0700,size=128m','--entrypoint=/bin/bash',IMAGE,'-c',script]);ck(re.fullmatch('[0-9a-f]{64}',cid) and owned(cid),'NOT_PRIVATE');cli(['container','start',cid]);
        for _ in range(65):
            c=subprocess.run(DOCKER+['exec','--user','11001:11001',cid,PG+'pg_isready','-q','-h','/work','-d','postgres'],capture_output=True,timeout=7)
            if c.returncode==0:break
            time.sleep(.15)
        else:raise RuntimeError('PG_NOT_READY')
        sql(BASELINE);sql("UPDATE public.participants SET status='online' WHERE company_id='A' AND id='finance'",'app_writer');base=history();created=True
        if SQL.is_file():sql(SQL.read_text(encoding='utf8'));sql("INSERT INTO de_guard.seats(workspace) VALUES ('A'),('B')");sql('GRANT USAGE ON SCHEMA de_guard TO lease_owner; GRANT EXECUTE ON FUNCTION de_guard.acquire(text,text,text,text,text,text) TO lease_owner;')
        # This case is the RED on a server without the DB-enforced fence.
        def prior_writer():
            nonlocal ps
            ps=subprocess.Popen(wire('app_writer'),stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE);ps.stdin.write(b"BEGIN; UPDATE public.participants SET status='online' WHERE company_id='A' AND id='finance';\n\\echo READY\n");ps.stdin.flush();ck(ps.stdout.readline().strip()==b'READY','FIRST_WRITER_NOT_READY')
            try:sql("SET lock_timeout='350ms'; "+lease,'lease_owner',{'55P03'})
            finally:
                ps.stdin.write(b'ROLLBACK;\n\\q\n');ps.stdin.flush();ps.communicate(timeout=6);ps=None
        step('inflight_writer_blocks_admission',prior_writer)
        step('arm_persistent_workspace_fence',lambda:ck(sql(lease,'lease_owner')=='t','LEASE_NOT_ARMED'))
        for label,q in [('worker_move',"UPDATE participants SET computer_id='fdev' WHERE company_id='A' AND id='sales'"),('dm_edit',"UPDATE messages SET body='changed' WHERE company_id='A' AND id='m1'"),('dm_insert',"INSERT INTO messages VALUES('A','m3','dm','x',NULL)"),('member_delete',"DELETE FROM conversation_members WHERE company_id='A' AND participant_id='owner'"),('room_move',"UPDATE conversations SET company_id='A',id='dm' WHERE company_id='B'"),('owning_human_departure',"UPDATE participants SET departed_at=now() WHERE company_id='A' AND id='owner'"),('assign_exclusive_device_to_sibling',"UPDATE participants SET computer_id='dev' WHERE company_id='A' AND id='finance'"),('move_protected_message_out',"UPDATE messages SET conversation_id='team' WHERE company_id='A' AND id='m1'"),('add_fenced_employee_to_another_room',"INSERT INTO conversation_members VALUES('A','team','sales')")]:
            step(label,lambda q=q:sql(q,'app_writer',{'55000'}))
        step('sibling_placement_and_heartbeat_remain_writable',lambda:ck(sql("UPDATE participants SET status='working' WHERE company_id='A' AND id='finance' RETURNING status",'app_writer')=='working' and sql("UPDATE computers SET last_seen_at=now() WHERE company_id='A' AND id='fdev' RETURNING (last_seen_at IS NOT NULL)::int",'app_writer')=='1','SIBLING_FROZEN'))
        step('other_conversation_writes_and_move_into_protected_room',lambda:(ck(sql("INSERT INTO messages VALUES('A','m9','team','finance-only',NULL) RETURNING id",'app_writer')=='m9','SIBLING_MESSAGE_BLOCKED'),sql("UPDATE messages SET conversation_id='dm' WHERE company_id='A' AND id='m9'",'app_writer',{'55000'})))
        step('ordinary_writer_cannot_impersonate_retirement',lambda:sql(auth+mutation+' COMMIT;','app_writer',{'55000'}));step('wrong_permit_rejected',lambda:sql(auth.replace(GID,'9'*32)+mutation+' COMMIT;','de_retire_worker',{'55000'}));step('foreign_workspace_remains_writable',lambda:sql("UPDATE conversations SET title='new' WHERE company_id='B' RETURNING title",'app_writer')=='new' or ck(False,'FOREIGN_BLOCKED'));step('cannot_release_or_truncate',lambda:(sql('DELETE FROM de_guard.seats','app_writer',{'42501'}),sql('TRUNCATE public.messages','app_writer',{'42501'})))
        step('cannot_retire_finance_using_sales_grant',lambda:sql(auth+"UPDATE participants SET status='resting',status_updated_at=now(),departed_at=now() WHERE company_id='A' AND id='finance'; COMMIT;",'de_retire_worker',{'55000'}));step('tombstone_before_device_revoke_rejected',lambda:sql(auth+"UPDATE participants SET status='resting',status_updated_at=now(),departed_at=now() WHERE company_id='A' AND id='sales'; COMMIT;",'de_retire_worker',{'55000'}));step('exact_device_revocation',lambda:sql(auth+mutation+' COMMIT;','de_retire_worker'));step('readback_revoked',lambda:ck(sql("SELECT (revoked_at IS NOT NULL AND credential_hash IS NULL AND status='offline')::int FROM computers WHERE company_id='A' AND id='dev'")=='1','NO_REVOKE'));step('exact_agent_tombstone',lambda:sql(auth+"UPDATE participants SET status='resting',status_updated_at=now(),departed_at=now() WHERE company_id='A' AND id='sales'; COMMIT;",'de_retire_worker'));step('readback_history_and_sibling',lambda:ck(history()==base and sql("SELECT (departed_at IS NOT NULL)::int FROM participants WHERE company_id='A' AND id='sales'")=='1' and sql("SELECT (departed_at IS NULL AND computer_id='fdev')::int FROM participants WHERE company_id='A' AND id='finance'")=='1','READBACK_MISMATCH'))
    except (Exception,KeyboardInterrupt) as e:why=str(e) if isinstance(e,RuntimeError) else type(e).__name__
    finally:
        if ps is not None:
            try:ps.kill();ps.communicate(timeout=4)
            except Exception:pass
        if safe:
            try:
                for i in members():
                    ck(owned(i),'TEARDOWN_ID');cli(['container','stop','--timeout=4',i]);cli(['container','rm',i]);
                cleanup=not members()
            except Exception:cleanup=False
    ok=why is None and cleanup and bool(items) and all(c['status']=='PASS' for c in items);result=dict(status='PASS' if ok else 'FAIL',exit=0 if ok else 2,reason=why,stage=stage,at=now(),fixture_schema_initialized=created,scope=SCOPE,inputs=specs,cleanup=cleanup,items=items);record(d/'result.json',result);print(json.dumps(dict(status=result['status'],reason=why,stage=stage,cleanup=cleanup,checks=len(items),receipt=(d/'result.json').relative_to(ROOT).as_posix())));return result['exit']
if __name__=='__main__':raise SystemExit(run())
