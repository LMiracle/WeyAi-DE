"""Isolated real HTTP over a Unix socket + real PG16 + real history_match. No Cumora/employee action.
HTTP is a native-shaped synthetic service, not the original Cumora router. It reads its own
PG history query, never the hash projection used by the independent SQL reader.
"""
from contextlib import closing
from http.server import BaseHTTPRequestHandler
from socketserver import UnixStreamServer
from pathlib import Path
from unittest.mock import patch
from hashlib import sha256
import json,os,pwd,re,secrets,subprocess as sp,sys,tempfile,threading
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];TEN=ROOT/'de-server/tenant';sys.path[:0]=[str(TEN),str(HERE.parent/'docker-departure-cleanup')]
import docker_history_member as member
import docker_history_pg as pg
import docker_departure_cleanup as clean
import docker_departure_stop as stop
import docker_departure_baseline as baseline
import test_cleanup as fx


def run():
    assert sys.platform=='linux' and os.geteuid()!=0
    claim=Path(sys.argv[1]).resolve(strict=True);assert claim.name=='start.json' and claim.parent.parent==HERE/'runs' and not claim.with_name('result.json').exists();start=json.loads(claim.read_bytes());assert all(sha256((ROOT/x).read_bytes()).hexdigest()==h for x,h in start['inputs'].items())
    base=Path('/usr/lib/postgresql/16/bin');user=pwd.getpwuid(os.geteuid()).pw_name;tmp=tempfile.TemporaryDirectory(dir='/dev/shm',prefix='weyde-member-read-');td=Path(tmp.name);data=td/'pg';sock=td/'pgsock';sock.mkdir(mode=0o700);origin_sock=td/'member.sock';env={'PATH':str(base)+':/usr/bin:/bin','LC_ALL':'C.UTF-8','PGPASSFILE':'/proc/self/fd/-1','HOME':'/nonexistent'}
    server=thread=None;started=stopped=False;fault=None;stage='init';checks=[];calls=[];sq=[];issued=[];switch={'bad_preview':False,'redirect':False};token=secrets.token_urlsafe(32)
    def need(ok,why):
        if not ok:raise ValueError(why)
    def passed(name):checks.append(name);print(json.dumps({'check':name}),flush=True)
    def proc(args,stdin=None):return sp.run(args,input=stdin,capture_output=True,timeout=35,env=env)
    def sql(text,role='seed'):
        r=proc([base/'psql','-XqAtw','-v','ON_ERROR_STOP=1','-h',sock,'-U',role,'-d','postgres'],text.encode());need(r.returncode==0,'SQL_READ' if role!='seed' else 'SEED_SQL');return r.stdout.decode().strip()
    def pin(p):s=p.stat();return s.st_dev,s.st_ino
    try:
        need(proc([base/'initdb','-D',data,'-U','seed','--auth-local=peer','--auth-host=reject','--encoding=UTF8','--no-locale']).returncode==0,'INITDB');(data/'pg_hba.conf').write_text('local all all peer map=isolated\n');(data/'pg_ident.conf').write_text(''.join('isolated '+user+' '+r+'\n' for r in ('seed','qa_reader','qa_http')));need(proc([base/'pg_ctl','-D',data,'-l',td/'log','-o',"-h '' -k "+str(sock)+" -c unix_socket_permissions=0700 -c shared_buffers=2MB -c max_connections=12",'-w','start']).returncode==0,'PG_START');started=True
        stage='seed';sql("REVOKE ALL ON DATABASE postgres FROM PUBLIC;REVOKE ALL ON SCHEMA public FROM PUBLIC;CREATE ROLE de_history_projector NOLOGIN;CREATE ROLE qa_reader LOGIN;CREATE ROLE qa_http LOGIN;GRANT CONNECT ON DATABASE postgres TO qa_reader,qa_http;GRANT USAGE ON SCHEMA public TO qa_http,de_history_projector;CREATE TABLE conversations(company_id text,id text PRIMARY KEY,kind text);CREATE TABLE conversation_members(company_id text,conversation_id text,participant_id text);CREATE TABLE messages(id text PRIMARY KEY,sequence int,author_id text,kind text,body text,quoted_message_id text,conversation_id text); GRANT SELECT ON conversations,conversation_members,messages TO de_history_projector;GRANT SELECT ON messages TO qa_http; INSERT INTO conversations VALUES('ws','room','direct'); INSERT INTO conversation_members VALUES('ws','room','owner'),('ws','room','employee');INSERT INTO messages SELECT 'm'||i,i,CASE WHEN i=101 THEN 'employee' ELSE 'owner' END,'text',CASE WHEN i=1 THEN repeat('原问😀',90) ELSE '消息'||i END,CASE WHEN i=101 THEN 'm1' END,'room' FROM generate_series(1,101)i;")
        template=(ROOT/'de-im/retirement-fence/evidence/history_reader.sql.in').read_text();need(template.count('-- HISTORY_ROWS_SQL')==1,'TEMPLATE');sql(template.replace('-- HISTORY_ROWS_SQL',(ROOT/'de-im/retirement-fence/evidence/history_rows.sql').read_text()));f=fx.Fixture(td/'unused');t=f.ticket;g=f.grant;scope={k:f.dep[k] for k in ('tenant','workspace','employee','room')}|dict(owner=g['owner'],request_id=t['request_id'],grant_id=g['grant_id'],snapshot_sha256=g['snapshot_sha256']);realm=secrets.token_hex(32);vals=[realm,*[scope[k] for k in ('tenant','workspace','employee','room','owner','grant_id','request_id','snapshot_sha256')]];need(all(re.fullmatch('[A-Za-z0-9_.-]+',v) for v in vals),'PARAMS');sql('INSERT INTO de_history.enrollment SELECT oid,rolname,'+','.join("'"+v+"'" for v in vals)+" FROM pg_roles WHERE rolname='qa_reader'; GRANT USAGE ON SCHEMA de_history TO qa_reader;GRANT EXECUTE ON FUNCTION de_history.read_summary(text) TO qa_reader;")
        pgwire=pg.LocalPgTransport(socket_dir=sock,dir_pin=pin(sock),socket_pin=pin(sock/'.s.PGSQL.5432'),server_os_user=user,role='qa_reader',database='postgres',port=5432)
        def ask(n):sq.append(n);return pgwire(n)
        dbread=pg.HistoryReader(scope,dict(role='qa_reader',database='postgres',database_oid=sql('SELECT oid FROM pg_database WHERE datname=current_database()'),realm=realm),ask)
        stmt='''SELECT coalesce(json_agg(json_build_object('id',x.id,'sequence',x.sequence,'conversationId',x.conversation_id,'kind',x.kind,'authorId',x.author_id,'body',x.body,'quotedMessageId',x.quoted_message_id,'quoted',CASE WHEN parent.id IS NOT NULL THEN json_build_object('id',parent.id,'sequence',parent.sequence,'authorId',parent.author_id,'kind',parent.kind,'body',left(parent.body,240)) END) ORDER BY x.sequence),'[]') FROM (SELECT * FROM public.messages WHERE conversation_id='room' AND sequence < %d ORDER BY sequence DESC LIMIT 100)x LEFT JOIN public.messages parent ON parent.conversation_id=x.conversation_id AND parent.id=x.quoted_message_id;'''
        class HTTP(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_GET(self):
                try:
                    need(self.headers.get_all('Authorization')==['Bearer '+token] and self.headers.get_all('X-Company-Id')==['ws'] and self.headers.get('Cache-Control')=='no-store','HEADER');status=200
                    if self.path=='/api/auth/me':
                        obj={'user':{'id':'owner','isAdmin':False},'companies':[{'id':'ws','role':'member'}],'activeCompanyId':'ws'};tag='principal'
                    else:
                        m=re.fullmatch(r'/api/conversations/room/messages\?limit=100(?:&before=([1-9][0-9]*))?',self.path);need(m,'OTHER_PATH');cursor=int(m[1]) if m[1] else 2**31;tag='next' if m[1] else 'first';obj=json.loads(sql(stmt%cursor,'qa_http'))
                        if switch['bad_preview'] and not m[1]:obj[-1]['quoted']['body']='fixture: changed preview only'
                        if switch['redirect']:status=302
                    calls.append((tag,status));raw=json.dumps(obj,ensure_ascii=False).encode();self.send_response(status);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(raw)))
                    if status==302:self.send_header('Location','/forbidden')
                    self.end_headers();self.wfile.write(raw)
                except Exception:self.send_error(500)
        server=UnixStreamServer(str(origin_sock),HTTP);os.chmod(origin_sock,0o600);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start();stage='scope'
        def secret():issued.append(1);return token
        kw=dict(path=origin_sock,dir_pin=pin(td),socket_pin=pin(origin_sock),peer_uid=os.geteuid(),workspace='ws',room='room',member_session=secret)
        wire=member.UnixMemberGET(**kw);mem=member.MemberHistoryReader(scope,wire);tags=dict(lease_id=f.lease_id,native_fence_sha256=f.proof['native_fence_sha256']);both=member.HistoryReaders(mem,dbread,**tags);ctx=scope|tags
        for bad in [dict(peer_uid=os.geteuid()+1),dict(socket_pin=(0,1))]:
            try:member.MemberHistoryReader(scope,member.UnixMemberGET(**(kw|bad))).for_lease(**tags)('member',ctx)
            except member.Problem:pass
            else:raise ValueError('UNPINNED_PEER_ACCEPTED')
        need(not issued and not calls,'SECRET_BEFORE_PEER');passed('wrong_process_uid_or_socket_inode_denied_before_session_is_read')
        stage='freeze';expected=[]
        for i in range(1,102):
            body='原问😀'*90 if i==1 else '消息'+str(i);expected.append(['m'+str(i),i,'employee' if i==101 else 'owner','text',fx.pin(body.encode()),None if i!=101 else ['m1',1,'owner','text',fx.pin(('原问😀'*90)[:240].encode())]])
        ref=clean.reference(t,g);obs=fx.raw(dict(ref,format='de-docker-native-observation/1',messages=101,quoted_messages=1,history_sha256=fx.pin(fx.raw(expected))));leaf=json.loads(f.fence_evidence);leaf.pop('pre_stop_history_sha256');leaf['format']='de-docker-cleanup-fence/1';desk=td/'stop.sqlite';stop.provision_journal(desk,history_required=True);anchor=baseline.identity(desk)
        with patch.object(clean.time,'time',return_value=fx.NOW):
            handle=clean.retain_history_once(desk,identity_pin=anchor,action_frame=fx.signed('ticket',t,fx.ORIGIN),inspection_frame=fx.signed('ticket',t|dict(format='de-docker-retire-inspect/1'),fx.ORIGIN),trust=f.trust(),collect=lambda:(fx.raw(leaf),obs,dbread.before()),window_valid=lambda:True)
            class Held:
                def frozen_history(self):return baseline.read_pinned(desk,anchor,handle['scope'],handle['seal'])[0]
                read_history=staticmethod(both.read_history)
            matched=lambda:clean.history_match(Held(),fx.pin(obs),t,g,f.proof,f.lease_id,lambda:None)
            need(matched()==fx.pin(obs) and calls==[(k,200) for k in ('principal','first','next','principal')] and len(set(sq))==len(sq)==2,'MATCH');passed('same_scope_live_unix_http_and_pg16_agree_on_101_messages_and_cross_page_quote')
            stage='mismatch';switch['bad_preview']=True;c0=len(sq)
            try:matched()
            except clean.Problem as exc:need(exc.code==clean.HISTORY,'NOT_HISTORY_REFUSAL')
            else:raise ValueError('BAD_QUOTE_ACCEPTED')
            need(len(sq)==c0,'SQL_FALLBACK');switch['bad_preview']=False;passed('changed_http_quote_only_rejected_without_sql_substitution')
            stage='redirect';switch['redirect']=True;c0=len(calls)
            try:both.read_history('member',ctx)
            except member.Problem:pass
            else:raise ValueError('REDIRECT_ACCEPTED')
            need(calls[c0:]==[('principal',200),('first',302)],'REDIRECT_FOLLOWED');passed('redirect_refused_no_alternate_path_or_retry')
    except Exception as e:fault=str(e) if type(e) is ValueError and re.fullmatch('[A-Z0-9_]{1,70}',str(e)) else e.code if isinstance(e,clean.Problem) else type(e).__name__
    finally:
        if server is not None:
            if thread is not None:server.shutdown();thread.join(4)
            server.server_close()
        if started or (data/'postmaster.pid').exists():stopped=proc([base/'pg_ctl','-D',data,'-m','fast','-w','stop']).returncode==0
        if stopped or not (data/'postmaster.pid').exists():tmp.cleanup()
        else:tmp._finalizer.detach()
        absent=not td.exists();rc=int(not(fault is None and stopped and absent));print(json.dumps(dict(claim=claim.parent.name,checks=checks,exit=rc,first_blocker=stage if fault else None,code=fault,owned_pg_stopped=stopped,owned_tmpfs_absent=absent,fixture_gets=calls,sql_reader_samples=len(sq),native_cumora_calls=0,worker_stops=0,business_deletions=0)));return rc
if __name__=='__main__':raise SystemExit(run())
