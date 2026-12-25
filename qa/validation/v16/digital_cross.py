"""Local DE directory / KB router / worker acceptance. Uses only disposable databases."""
import sys, os, json, subprocess, ssl, secrets, time, tempfile
from pathlib import Path
from types import SimpleNamespace
root = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(root/'de-server/tenant'), str(root/'de-client/enterprise16')]
from test_kb_directory import ROOT as TOKEN_ROOT, Directory, TOKEN, PATH, MODEL, URL, patch
from knowledge26 import lookup

if len(sys.argv)>1 and sys.argv[1]=='worker':
    _, _, origin, cert, employee, want = sys.argv
    model = SimpleNamespace(wey_token=True, headers={'Authorization':'Bearer synthetic-model-key'})
    result = lookup(None,'fixture',employee,model,'spindle sensor',origin=origin,context=ssl.create_default_context(cafile=cert))
    if want=='allow' and 'indexed.txt' in result or want=='deny' and result=='当前员工无权访问指定知识库。':
        sys.exit(0)
    raise SystemExit(result)

if len(sys.argv)>1 and sys.argv[1]=='warm':
    import hashlib, knowledge26, worker16
    from functools import partial
    _, _, origin, cert, employee = sys.argv
    # Only the IM wire is simulated; NativeDirect owns admission, SQLite and replies.
    rows=[]
    def cli(op,packet):
        assert op=='cli'
        args=json.loads(packet)['argv']
        if args==['messages','dm','--json']:
            return dict(ok=True,exitCode=0,text=json.dumps(rows))
        assert args[:3]==['reply','dm','--quote'] and args[4]=='--'
        mid='m-'+str(len(rows)+1)
        rows.append(dict(id=mid,sequence=len(rows)+1,author_id=employee,quoted_message_id=args[3],body=args[5],kind='text'))
        return dict(ok=True,exitCode=0,sideEffects=[dict(authorId=employee,conversationId='dm',quotedMessageId=args[3],messageId=mid)])
    peer=SimpleNamespace(_api=cli,_token='fixture',port=SimpleNamespace(request=lambda *a,**kw:None),turn=SimpleNamespace(binding={'workspace':'fixture'}))
    profile=dict(name='Bot',role='test',agent='',soul='',memory='',rules='',owner='A-backup',model='local')
    record=dict(profile=profile,digest=hashlib.sha256(worker16.encode(profile)).hexdigest())
    with tempfile.TemporaryDirectory() as tmp:
        host=worker16.TextHost(None,tmp,record)
        host.kb_binding=('fixture',employee,SimpleNamespace(wey_token=True,headers={'Authorization':'Bearer synthetic-model-key'}))
        host.kb_policy=lambda:False
        dm=worker16.NativeDirect(host,peer,dict(tenant='fixture',direct='dm',group='fixture',owner='101',employee=employee))
        host.resume(time.time()+270)
        try:
            with patch.object(knowledge26,'action',partial(knowledge26.action,origin=origin,context=ssl.create_default_context(cafile=cert))):
                for line in sys.stdin:
                    body=json.loads(line)
                    seq=len(rows)+1
                    rows.append(dict(id='m-'+str(seq),sequence=seq,kind='text',author_id='101',body=body))
                    dm.next_poll=0;dm.poll()
                    assert len(rows)==seq+1 and rows[-1]['quoted_message_id']=='m-'+str(seq)
                    dm.next_poll=0;dm.poll()
                    assert len(rows)==seq+1 and dm.cursor==seq+1
                    print(json.dumps(rows[-1]['body']),flush=True)
        finally:
            host.pause();host.bridge.close()
    sys.exit(0)

class Cross(Directory):
    def member(self,user):
        dept = self.org.dispatch(TOKEN_ROOT,'createDepartment',dict(tenantId=self.t,name=user))['id']
        person = self.org.dispatch(TOKEN_ROOT,'createMember',dict(tenantId=self.t,department=dept,name=user))['id']
        self.org.dispatch(TOKEN_ROOT,'bindWey',dict(tenantId=self.t,id=person,orgId='42',userId={'11':'101','12':'100'}[user]))
        return person

    def check(self):
        self.start()
        wrap = self.data/'wrap'
        wrap.write_bytes(os.urandom(32))
        helper = self.data/'grant16.mjs'
        helper.write_text((root/'de-server/tenant/grant16.mjs').read_text(encoding='utf8').replace(
            '/run/secrets/de_slot_wrap', wrap.as_posix()), encoding='utf8')
        self.enterContext(patch('provider16.COMMAND', ['node', str(helper)]))
        raw = 'synthetic-model-key'
        e = self.provider.reserve(self.t, self.owner, dict(name='Bot',role='hidden',modelName=MODEL,
                                  weyEndpoint=URL), {'one'}, raw)
        self.fleet.change(self.t,e,'pending','running')
        kb=Path(sys.argv[1]).resolve()
        source=kb/'internal/api/search_maas_mysql_test.go'
        text=source.read_text(encoding='utf8')
        def inject(old,new):
            nonlocal text
            self.assertEqual(text.count(old),1,old)
            text=text.replace(old,new)
        inject('case viewerKey:', 'case viewerKey, "synthetic-model-key":')
        inject('"bytes"', '"bytes"; "crypto/tls"; "crypto/x509"; osexec "os/exec"; "encoding/pem"')
        case='case "GET " + dataset:'
        inject(case,Path(__file__).with_suffix('.engine.inc').read_text(encoding='utf8')+'\n'+case)
        anchor='search(foreignKey, "7 bar"'
        inject(anchor, Path(__file__).with_suffix('.go.inc').read_text(encoding='utf8')+'\n'+anchor)
        overlay=self.data/'overlay.json'
        test=self.data/'cross.go'
        test.write_text(text,encoding='utf8')
        overlay.write_text(json.dumps({'Replace':{str(source):str(test)}}))
        pw=secrets.token_hex(18)
        def docker(*args):
            return subprocess.check_output(['docker',*args],text=True).strip()
        cid=docker('run','--rm','-d','--pull=never','-p','127.0.0.1::3306','-e','MYSQL_ROOT_PASSWORD='+pw,'-e','MYSQL_DATABASE=maas_sql_fixture','-e','MYSQL_USER=models_v2_test','-e','MYSQL_PASSWORD='+pw,'mysql:8.0.40')
        self.addCleanup(docker,'rm','-f',cid)
        port=docker('port',cid,'3306/tcp').split(':')[-1]
        for _ in range(60):
            if not subprocess.call(['docker','exec',cid,'mysqladmin','-h127.0.0.1','ping','-uroot','-p'+pw],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL):break
            time.sleep(1)
        docker('exec',cid,'mysql','-uroot','-p'+pw,'-e',"CREATE DATABASE digital_fixture; GRANT ALL ON digital_fixture.* TO 'models_v2_test'@'%';")
        prefix=f'models_v2_test:{pw}@tcp(127.0.0.1:{port})/'
        env=dict(os.environ, KB_DE_DIRECTORY_URL=f'https://127.0.0.1:{self.port}'+PATH, KB_DE_PROVIDER_ID='search-fixture',
                 CROSS_CERT=str(self.data/'cert.pem'), CROSS_EMPLOYEE=e, CROSS_DRIVER=str(Path(__file__).resolve()), CROSS_PY=sys.executable,
                 KB_DIGITAL_FIXTURE_DSN=prefix+'digital_fixture?parseTime=true',KB_SEARCH_MAAS_SQL_TEST_DSN=prefix+'maas_sql_fixture?parseTime=true')
        env.pop('KB_SEARCH_CAPTURE',None)
        subprocess.run(['go','test','-overlay',str(overlay),'-count=1','-v','-run','^Test(DigitalGrantsMySQL|SearchMaaSOriginalMySQL)$','./internal/kb','./internal/api'],cwd=kb,env=env,check=True,timeout=270)

case=Cross('check')
try:
    case.setUp()
    case.check()
finally:
    case.doCleanups()