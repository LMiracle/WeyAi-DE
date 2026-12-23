"""Isolated N2 Docker Desktop rehearsal; never use a customer network or credentials."""
import base64,os,sys,secrets,time,json,ssl,subprocess as sp,urllib.request as http,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
PINS={'server': 'sha256:889da1b30b7efb9c6dbb7362f9812e1cfb88911c34b05f0c3b27e68b72f43e1c', 'worker': 'sha256:d3d01196e9120a9b7a0be5625b6d444506178cbea31e8ba1bb0136509fe9cf02', 'im': 'sha256:1d518b770d77a437851c7d04a4f4cb70f6442875c310e4a3d794468bac394b46', 'de-node-claim23': '344fc057042b7412c4bafdee433651cf08ae2a8732fb0c9eec72957f61109269', 'runtime-edge': '3bd73dc6f91a861218e16106eb9048d7f3920090070695afeb348c57e27f99fa'}
inflight='--inflight' in sys.argv
soak='--soak26' in sys.argv
load25=soak or inflight or '--load25' in sys.argv
if load25 and sys.argv[1:] not in (['--load25'],['--inflight'],['--soak26']):raise ValueError('isolated load only')
collab='--collab-local' in sys.argv
voice54=collab or '--voice54' in sys.argv
voice53=voice54 or '--voice53' in sys.argv
mentions53=voice53 or '--mentions53' in sys.argv
group25=mentions53 or '--group25' in sys.argv
recover='--migration-recovery' in sys.argv
resume23=sys.argv[1:]==['--rc60-resume'] or '--migration-resume' in sys.argv
reject=sys.argv[1:]==['--rc60-fence'] or '--migration-reject' in sys.argv
claimed=sys.argv[1:]==['--rc60-claimed'] or reject or '--migration-claimed' in sys.argv
bad60=sys.argv[1:]==['--rc60-corrupt']
miss60=bad60 or sys.argv[1:]==['--rc60-fetch']
auth7=sys.argv[1:]==['--rc7-auth-restore']
rotate7=auth7 or os.getenv('DE_RC7_ROTATE')=='1' and sys.argv[1:] in (['--rc60-chat-move'],['--rc60-chat-rollback'])
continuity60=auth7 or sys.argv[1:] in (['--rc60-chat-move'],['--rc60-chat-rollback'])
rollback60=sys.argv[1:]==['--rc60-chat-rollback'] or sys.argv[1:]==['--rc60-grant-rollback']
grant60=continuity60 or rollback60 or sys.argv[1:] in (['--rc60-grant'],['--rc60-grant-move'])
rc60=grant60 or miss60 or sys.argv[1:] in (['--rc60-abort'],['--rc60-move'],['--rc60-resume'],['--rc60-fence'],['--rc60-claimed'])
abort23=sys.argv[1:]==['--rc60-abort'] or claimed or '--migration-abort' in sys.argv
cutover=rc60 or abort23 or resume23 or recover or '--migration-cutover' in sys.argv
copy23=cutover or '--migration-copy' in sys.argv
freeze=copy23 or '--migration-freeze' in sys.argv
migration=freeze or '--migration-pause' in sys.argv
retry28=sys.argv[1:]==['--retry28']
kb27=retry28 or sys.argv[1:]==['--kb27']
life='--life25' in sys.argv
fail4=sys.argv[1:]==['--rc4-failure']
bad51=sys.argv[1:]==['--image51-bad']
drop51=sys.argv[1:]==['--image51-drop']
image51=drop51 or bad51 or sys.argv[1:]==['--image51']
long51=sys.argv[1:]==['--auto51-long']
space51=sys.argv[1:]==['--auto51-space']
failure51=sys.argv[1:]==['--auto51-failure']
verify51=sys.argv[1:]==['--verify51']
restart52=sys.argv[1:]==['--batch52-restart']
cancel52=sys.argv[1:]==['--batch52-cancel']
shared52=sys.argv[1:]==['--batch52-shared']
retry52=sys.argv[1:]==['--batch52-retry']
batch52=shared52 or retry52 or restart52 or cancel52 or sys.argv[1:]==['--batch52']
live53=sys.argv[1:]==['--protect53-live']
inspect53=sys.argv[1:]==['--switch53-inspect']
crash53={'--switch53-inspect':'after','--switch53-before':'before','--switch53-after':'after'}.get(sys.argv[1]) if len(sys.argv)==2 else None
revoked53=sys.argv[1:]==['--switch53-revoked']
health53=sys.argv[1:]==['--switch53-health']
maint7=sys.argv[1:]==['--rc7-maintenance']
ops7=maint7 or sys.argv[1:]==['--rc7-ops']
switch53=ops7 or revoked53 or health53 or bool(crash53) or sys.argv[1:] in (['--switch53'],['--switch53-drift'])
merge53=switch53 or sys.argv[1:] in (['--merge53'],['--merge53-drift'])
compare53=merge53 or sys.argv[1:]==['--compare53']
retention53=sys.argv[1:]==['--retention53']
stage53=retention53 or compare53 or sys.argv[1:]==['--stage53']
protect53=stage53 or live53 or sys.argv[1:]==['--protect53']
restore53=protect53 or sys.argv[1:]==['--restore53']
schedule53=sys.argv[1:]==['--schedule53']
manual53=schedule53 or restore53 or sys.argv[1:]==['--manual53']
audit53=manual53 or sys.argv[1:]==['--audit53']
auto51=audit53 or batch52 or verify51 or image51 or long51 or space51 or failure51 or sys.argv[1:]==['--auto51']
close4=auto51 or sys.argv[1:]==['--rc4-close']
apply4=close4 or fail4 or sys.argv[1:]==['--rc4-apply']
snap4=apply4 or sys.argv[1:]==['--rc4-snapshot']
scope42=sys.argv[1:]==['--scope42']
monitor44=sys.argv[1:]==['--monitor44']
auto42=shared52 or monitor44 or scope42 or sys.argv[1:]==['--auto42']
pool42=auto42 or sys.argv[1:]==['--pool42']
probe4=pool42 or snap4 or sys.argv[1:]==['--rc4-check']
server='weyai-de16-server:retention53' if retention53 else 'weyai-de16-server:inspect53' if mentions53 or inspect53 else 'weyai-de16-server:gate53' if switch53 else 'weyai-de16-server:switch53' if switch53 else 'weyai-de16-server:merge53' if merge53 else 'weyai-de16-server:compare53' if compare53 else 'weyai-de16-server:stage53' if stage53 else 'weyai-de16-server:protect53' if protect53 else 'weyai-de16-server:schedule53' if schedule53 else 'weyai-de16-server:manual53' if manual53 else 'weyai-de16-server:rc53' if audit53 else 'weyai-de16-server:rc52' if batch52 else 'weyai-de16-server:rc51' if auto51 else 'weyai-de16-server:console44' if monitor44 else 'weyai-de16-server:pool42' if pool42 else 'weyai-de16-server:rc4apply' if apply4 else 'weyai-de16-server:rc4snap' if snap4 else 'weyai-de16-server:rc4check' if probe4 else 'weyai-de16-server:kb28' if retry28 else 'weyai-de16-server:kb27' if kb27 else 'sha256:8648a6eab10b0342e21e8381b9e134d80b96e8d0e4189aea65c82ced6765eef4' if load25 else 'weyai-de16-server:life25' if life else 'weyai-de16-server:govern24' if '--grant' in sys.argv else 'weyai-de16-server:claim23' if cutover else 'weyai-de16-server:copy23' if copy23 else 'weyai-de16-server:freeze23' if freeze else 'weyai-de16-server:pause23' if migration else 'weyai-de16-server:nodegrant20'
tag='denodeqa-'+secrets.token_hex(8)
env=dict(os.environ,DE_INTERNAL_TOKEN=secrets.token_hex(32),DE_BOOTSTRAP_TOKEN=secrets.token_hex(32),DE_IM_SIGNING_KEY='')
password=secrets.token_urlsafe(22)

def docker(*args,stdin=None):
    p=sp.run(['docker',*args],cwd=ROOT,env=env,input=stdin,capture_output=True,timeout=210)
    if p.returncode:raise RuntimeError('docker '+args[0]+' failed: '+p.stderr.decode(errors='replace')[-180:])
    return p.stdout.decode().strip()

def launch(role,*args):
    networks=['--network',tag+'-im' if role=='im' else tag,'--network-alias',role] if role!='server' else ['--network',tag+'-admin']
    cid=docker('run','--pull','never','-d',*networks,'--label','qa.scope='+tag,*args)
    if role=='server':docker('network','connect','--alias','server',tag,cid)
    if role in ('server','edge'):docker('network','connect','--alias',role,tag+'-im',cid)
    return cid

def healthy(cid):
    for _ in range(65):
        status=docker('inspect','-f','{{.State.Health.Status}}',cid)
        if status=='healthy':return
        if status=='unhealthy':break
        time.sleep(1)
    raise RuntimeError('container not healthy')

def main(home):
    global node_id,dest_id,server
    bundle=Path(os.environ['DE_RC6_QA_BUNDLE']) if continuity60 and 'DE_RC6_QA_BUNDLE' in os.environ else None
    bundle7=bool(bundle and os.getenv('DE_RC7_PACKAGE')=='1')
    binaries=bundle if bundle else ROOT/'dist'
    im_image='weyai-de16-im:transfer23' if cutover else 'weyai-de16-im:large20'
    if rc60 or ops7:
        import hashlib
        server='weyai-de16-server:ui60';im_image='weyai-de16-im:collab-local'
        if bundle:
            manifest=json.loads((bundle/'images.json').read_bytes())
            server,im_image=manifest['server'],manifest['im']
        if maint7:server='weyai-de16-server:pause7'
        for image,digest in [(server,'ccbced9b501f59d4b2afca688cb407ca696a35f54486b95efa20bfe571a76fa1' if maint7 or bundle7 else '67b88fdd54b438b57c0436110e308a1668c3a2a999261aec8748064bfd58f275'),(im_image,'e93c764058b8c2a9820582378d35650a567658dca1e936e0bf1007674045c5b7')]:
            assert docker('image','inspect','-f','{{.Id}}',image)=='sha256:'+digest
        for path,digest in [('rc6/de-node-rollback','95cedb76b2fb68005096ef4763958fd3fec599d8c0712f8a0d67fdbabb4cd6d0'),('node20/runtime-edge',PINS['runtime-edge'])]:
            assert hashlib.sha256((binaries/path).read_bytes()).hexdigest()==digest
    elif cutover:
        import hashlib
        for name in ('de-node-claim23','runtime-edge'):
            assert hashlib.sha256((ROOT/'dist/node20'/name).read_bytes()).hexdigest()==PINS[name], name
        server=PINS['server'];im_image=PINS['im']
        for image in (server,im_image,PINS['worker']):assert docker('image','inspect','-f','{{.Id}}',image)==image
        print('PINNED',json.dumps(PINS,sort_keys=True),flush=True)
    if kb27:
        import shutil
        with tempfile.TemporaryDirectory(dir=ROOT/'.de16') as tmp:
            folder=Path(tmp);shutil.copyfile(Path(__file__).with_name('kb27_fixture.py'),folder/'fixture.py')
            sp.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=localhost','-addext','subjectAltName=IP:127.0.0.1','-keyout',folder/'qa.key','-out',folder/'qa.crt'],check=True,stderr=sp.DEVNULL)
            spec=b'FROM weyai-de16-worker:kb27\nCOPY --chown=10001:10001 . /\nENTRYPOINT ["/usr/bin/python3","-B","/fixture.py"]\n'
            if retry28:spec+=b'ENV QA_DROP_POLICY=1\n'
            test_image=docker('build','--network','none','--pull=false','-q','-f','-',tmp,stdin=spec)
    worker=docker('image' ,'inspect','-f','{{.Id}}','sha256:bdd4848358acd1bbbe7b9d3297c3509311f099bf64593e488a61fd3579b21dc4' if ops7 else manifest['candidate'] if bundle else 'weyai-de16-worker:collab-qa54' if rc60 else test_image if kb27 else 'weyai-de16-worker:recover26' if probe4 or load25 else 'weyai-de16-worker:life25' if life else 'weyai-de16-worker:group25' if group25 else PINS['worker'] if cutover else 'weyai-de16-worker:edge20')
    assert (worker=='sha256:bdd4848358acd1bbbe7b9d3297c3509311f099bf64593e488a61fd3579b21dc4' if ops7 else worker=='sha256:bd96060a1baf407cbf0ba79a8b546bd8837a41e884b8cdc1c9cc4cad8f1e7d43' if bundle7 else worker=='sha256:cac2c13700c56e71f703cd6e3b15923987b058641d56924987811d86ee98da90' if rc60 else worker==test_image if kb27 else worker=='sha256:8b32703fff557f083a05084e2681faec5422a3971faa2b55d73955900e7d6937' if probe4 or load25 else worker=='sha256:bb4f2e0399755f6a8ea42232d6476c00644823ddfdc6315c4c7a34b0f3679d10' if life or load25 else worker=='sha256:886e137c355b6c7168cf24062410e5f0ef473125520a54cef814a311a4fa474b' if group25 else worker=='sha256:d3d01196e9120a9b7a0be5625b6d444506178cbea31e8ba1bb0136509fe9cf02' if cutover else worker.startswith('sha256:efc167992c94'))
    if health53:
        worker=docker('image','inspect','-f','{{.Id}}','weyai-de16-worker:qa-health53')
        assert worker=='sha256:aa454de8f096625c0a4ccfe68ee08cf1d2f4f16ae569770bd7fddcecce8abb82'
    if collab:
        worker=docker('image','inspect','-f','{{.Id}}','weyai-de16-worker:collab-qa54')
        assert worker=='sha256:cac2c13700c56e71f703cd6e3b15923987b058641d56924987811d86ee98da90'
    elif voice54:
        worker=docker('image','inspect','-f','{{.Id}}','weyai-de16-worker:voice54')
        assert worker=='sha256:bdd4848358acd1bbbe7b9d3297c3509311f099bf64593e488a61fd3579b21dc4'
    elif voice53:
        worker=docker('image','inspect','-f','{{.Id}}','weyai-de16-worker:voice53')
        assert worker=='sha256:2239f73d6cbe5b6b940811031c6bd22c3cfece11f86492803d169002c007e4ce'
    elif mentions53:
        worker=docker('image','inspect','-f','{{.Id}}','weyai-de16-worker:mentions53')
        assert worker=='sha256:f488c7eb39c43b26c3917fa45d5fc77390b3953e4ea3ff16a17330c78302db2e'
    if long51:
        worker=docker('image','inspect','-f','{{.Id}}','weyai-de16-worker:rc51')
        assert worker=='sha256:05359fe46c8d30fcf75ac62e19f2e715e79f8b4b9e80fbab67e2258cddbc963c'
    sp.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=server','-addext','subjectAltName=IP:127.0.0.1,DNS:server','-keyout',home/'key','-out',home/'ca'],capture_output=True,check=True)
    (home/'task-key').write_bytes(secrets.token_bytes(32))
    external=grant60 or pool42 or kb27 or life or '--grant' in sys.argv
    assert not(external and '--ui' in sys.argv)
    (home/'server-wrap').write_bytes(secrets.token_bytes(32))
    private=home.parent/(home.name+'-private');private.mkdir(mode=0o700)
    (private/'wrap').write_bytes(secrets.token_bytes(32))
    if continuity60:
        # Keep the production worker entrypoint and all code unchanged. Trust only this private test peer.
        synthetic=secrets.token_hex(32);replacement=secrets.token_hex(32)
        if bundle:
            for ext in ('crt','key'):(private/('peer.'+ext)).write_bytes((bundle/('peer.'+ext)).read_bytes())
            worker=(bundle/'qa-image').read_text().strip()
            assert docker('image','inspect','-f','{{.Id}}',worker)==worker
            print('PASS shared TLS worker',worker)
        else:
            sp.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=fixture.invalid','-addext','subjectAltName=DNS:fixture.invalid,DNS:kb.weytoken.com','-keyout',private/'peer.key','-out',private/'peer.crt'],check=True,stderr=sp.DEVNULL)
            with tempfile.TemporaryDirectory(dir=ROOT/'.de16') as tmp:
                (Path(tmp)/'peer.crt').write_bytes((private/'peer.crt').read_bytes())
                spec=('FROM weyai-de16-worker:collab-qa54\nCOPY peer.crt /usr/lib/ssl/cert.pem\n').encode()
                worker=docker('build','--network','none','--pull=false','-q','-f','-',tmp,stdin=spec)
                print('QA trust-only worker',worker)
        assert docker('network','inspect','-f','{{.Internal}}',tag)=='true'
        peer=launch('fixture.invalid','--network-alias','kb.weytoken.com','--entrypoint','python3','-v',str(private/'peer.key')+':/key:ro','-v',str(private/'peer.crt')+':/cert:ro','-v',str(Path(__file__).resolve().parent)+':/qa:ro',server,'-B','/qa/continuity60.py',hashlib.sha256(('Bearer '+synthetic).encode()).hexdigest(),*([hashlib.sha256(('Bearer '+replacement).encode()).hexdigest()] if rotate7 else []))
    if cutover:env['DE_TRANSFER_KEY']=secrets.token_hex(32)
    transfer_env=['-e','DE_TRANSFER_KEY'] if cutover else []
    if maint7:
        env['DE_IM_SIGNING_KEY']=secrets.token_hex(32);transfer_env=['-e','DE_IM_SIGNING_KEY']
    if group25:
        assert not (migration or external)
        env['DE_IM_SIGNING_KEY']=secrets.token_hex(32);transfer_env=['-e','DE_IM_SIGNING_KEY'];im_image='weyai-de16-im:group25'
    if load25:
        im_image='sha256:93cfd72ea6644cade764333cab2d1609f70d4c24ffa1f9103c266edb20d057e5'
        transfer_env=['-v',str(Path(__file__).with_name('load25.cjs').resolve())+':/load25.cjs:ro']
    if scope42:
        env['DE_IM_SIGNING_KEY']=secrets.token_hex(32);transfer_env=['-e','DE_IM_SIGNING_KEY']
        im_image='sha256:93cfd72ea6644cade764333cab2d1609f70d4c24ffa1f9103c266edb20d057e5'
        for name in ['main.mjs','member-api.mjs','service-scope.mjs']:transfer_env.extend(['-v',str(ROOT/'de-im/enterprise16'/name)+':/app/'+name+':ro'])
    if switch53 and not ops7:im_image='weyai-de16-im:switch53'
    if retention53 or collab:im_image='weyai-de16-im:collab-local'
    elif mentions53:im_image='weyai-de16-im:voice54' if voice54 else 'weyai-de16-im:voice53' if voice53 else 'weyai-de16-im:mentions53'
    im=launch('im',*transfer_env,'--tmpfs','/state:rw,size=512m','--tmpfs','/run:rw','-e','DE_INTERNAL_TOKEN',im_image)
    if close4:model_fixture=launch('host.docker.internal','--entrypoint','python3','-v',str(Path(__file__).resolve().parent)+':/qa:ro',server,'-B','/qa/rc4_recall_fixture.py')
    else:model_fixture=launch('host.docker.internal','--entrypoint','python3','-v',str(Path(__file__).with_name('model_fixture.py').resolve())+':/fixture.py:ro',server,'-B','/fixture.py')
    healthy(im)
    sp.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=edge','-addext','subjectAltName=DNS:edge','-keyout',private/'edge.key','-out',private/'edge.crt'],capture_output=True,check=True)
    edge=launch('edge','--entrypoint','/runtime-edge','-v',str(binaries/'node20/runtime-edge')+':/runtime-edge:ro','-v',str(private/'edge.key')+':/key:ro','-v',str(private/'edge.crt')+':/cert:ro',server,'-listen',':8443','-cert','/cert','-key','/key')
    start=['--entrypoint','python3','-v',str(ROOT/'qa/validation/node20/crash23.py')+':/crash23.py:ro'] if recover else []
    if close4 and not ops7 and not batch52 and not schedule53:start=['--entrypoint','python3','-v',str(ROOT/'qa/validation/node20'/('unknown51.py' if verify51 else 'drop_image51.py' if drop51 else 'drop_rc4.py'))+':/crash23.py:ro']
    if resume23:start=['--entrypoint','python3','-v',str(ROOT/'qa/validation/node20/drop23.py')+':/crash23.py:ro']
    if claimed:start=['--entrypoint','python3','-v',str(ROOT/'qa/validation/node20/claim23.py')+':/crash23.py:ro']
    if probe4:
        catalog={'rc3':'sha256:1c2eb5d3bc682becc828c28b4a85fffd861af61a437c4a4df9a145dfcbf06801','current':worker,'missing':'sha256:'+'1'*64,'wrong':docker('image','inspect','-f','{{.Id}}',server)}
        if image51:
            store=ROOT/'dist/rc51/qa-store';pin,=json.loads((store/'index.json').read_text())
            assert not docker('image','ls','-q','--no-trunc','--filter','dangling=true').count(pin)
            assert sp.run(['docker','image','inspect',pin],stdout=sp.DEVNULL,stderr=sp.DEVNULL).returncode!=0,'QA target must start absent'
            catalog['rc3']=pin
            if bad51:
                store=home/'bad';store.mkdir();(store/'index.json').write_text(json.dumps({pin:dict(size=7,sha256='a'*64)}));(store/('a'*64+'.tar.gz')).write_bytes(b'invalid')
            transfer_env.extend(['-v',str(store)+':/store:ro','-e','DE_IMAGE_STORE=/store'])
        if fail4 or failure51:
            catalog['rc3']=docker('build','--network','none','--pull=false','-q','-',stdin=b'FROM weyai-de16-worker:kb27\nHEALTHCHECK --interval=2s --timeout=1s --retries=1 CMD ["/bin/false"]\n')
        if ops7:
            catalog={'rc3':'sha256:bd96060a1baf407cbf0ba79a8b546bd8837a41e884b8cdc1c9cc4cad8f1e7d43' if maint7 else 'sha256:cac2c13700c56e71f703cd6e3b15923987b058641d56924987811d86ee98da90'}
            assert docker('image','inspect','-f','{{.Id}}',catalog['rc3'])==catalog['rc3']
        if not manual53 or ops7:transfer_env.extend(['-e','DE_WORKER_CATALOG='+json.dumps(catalog)])
    if miss60:
        store=home/'image-store';store.mkdir()
        assert hashlib.sha256((ROOT/'dist/rc6/qa-miss').read_bytes()).hexdigest()=='d221f91e18e3bd298ead364935e5c0d0e9a03b6e7529a3c2d45bb398ba5466ae'
        if bad60:
            (store/'index.json').write_text(json.dumps({worker:dict(size=7,sha256='a'*64)}));(store/('a'*64+'.tar.gz')).write_bytes(b'invalid')
        else:
            import zipfile
            package=ROOT/'dist/WeyAi-DE-2.0.0-rc.5.3-qa.zip'
            with package.open('rb') as stream:assert hashlib.file_digest(stream,'sha256').hexdigest()=='08a85c1a87c16742bd642aa7526160fd8893e50d784ffa9680e6afe907ce8bfa'
            with zipfile.ZipFile(package) as z:
                manifest=z.read('store/index.json');digest=json.loads(manifest)[worker]['sha256'];(store/'index.json').write_bytes(manifest)
                (store/(digest+'.tar.gz')).write_bytes(z.read('store/'+digest+'.tar.gz'))
        transfer_env.extend(['-v',str(store)+':/image-store:ro','-e','DE_IMAGE_STORE=/image-store'])
    if continuity60 or rollback60 or '--rc60-grant-move' in sys.argv:transfer_env+=['-e','DE_RC6_REBIND=isolated-test']
    cid=launch('server',*start,*transfer_env,'-e','DE_MIGRATION_MODE='+('isolated-cutover-test' if cutover else 'isolated-copy-test' if copy23 else 'isolated-freeze-test' if freeze else 'isolated-pause-test' if migration else 'disabled'),'-v',str(home/'server-wrap')+':/run/secrets/de_slot_wrap:ro','-e','DE_NODE_PUBLIC_KEYS=/qa','-e','DE_WEYTOKEN_URL=https://fixture.invalid/v1','-p','127.0.0.1::8080','-v',str(home)+':/qa:ro','-v','/data','-e','DE_INTERNAL_TOKEN','-e','DE_BOOTSTRAP_TOKEN','-e','DE_IM_URL=http://im:8080','-e','DE_DSH16=1','-e','DE_SERVER_TLS_CERT=/qa/ca','-e','DE_SERVER_TLS_KEY=/qa/key','-e','DE_SERVER_CA=/qa/ca','-e','DE_NODE_TASK_KEY_FILE=/qa/task-key','-e','DE_NODE_IMAGE='+worker,server,*(['-B','/crash23.py'] if recover or resume23 or claimed or (close4 and not ops7 and not batch52 and not schedule53) else []))
    healthy(cid);docker('exec','-i',cid,'python3','-B','login16.py',stdin=(password+'\n').encode())
    url='https://'+docker('port',cid,'8080/tcp')
    opener=http.build_opener(http.ProxyHandler({}),http.HTTPSHandler(context=ssl.create_default_context(cafile=str(home/'ca'))))
    session=''
    def api(op,**data):
        req=http.Request(url+'/api/'+op,json.dumps(data).encode(),{'Content-Type':'application/json','Authorization':'Bearer '+session})
        try:
            with opener.open(req,timeout=25) as r:return json.load(r)
        except http.HTTPError as e:raise RuntimeError((op,e.code,json.load(e).get('error'))) from None
    session=api('login',username='admin',password=password)['session']
    tenant=api('createTenant',name='节点隔离验收')['id']
    def scoped(op,**kw):return api(op,tenantId=tenant,**kw)
    dep=scoped('createDepartment',name='测试')['id'];member=scoped('createMember',name='测试负责人',department=dep)
    inv=scoped('nodeInvite',name='Docker Linux');node_id=inv['nodeId']
    # Docker Desktop exposes a daemon-side path different from the Windows path.
    source=docker('inspect','-f','{{range .Mounts}}{{if eq .Destination "/qa"}}{{.Source}}{{end}}{{end}}',cid)
    if Path(source)==home:source='/run/desktop/mnt/host/d/'+home.as_posix()[3:]
    assert source.startswith('/run/desktop/mnt/host/d/') and source.endswith(home.name),source
    wrap=source+'-private/wrap'
    if external:
        public=docker('run','--rm','-i','--network','none','--entrypoint','node','-v',str(private/'wrap')+':/run/secrets/de_slot_wrap:ro',server,'/enterprise/grant16.mjs','public',stdin=b'{}')
        assert len(public)==64
        (home/(node_id+'.pub')).write_text(public)
    # Only the trusted QA node has access to the local Docker API. Worker receives no socket.
    extras=['--tmpfs','/state:rw,size=64m,mode=0700'] if space51 else []
    if pool42:
        second=api('createTenant',name='企业乙')['id']
        def other(op,**kw):return api(op,tenantId=second,**kw)
        dep2=other('createDepartment',name='测试')['id'];owner2=other('createMember',name='负责人乙',department=dep2)['id']
        if auto42:extras=['-e','DE_POOL_RELAY='+edge]
    if pool42 and not auto42:
        (private/'wrap2').write_bytes(secrets.token_bytes(32));extras=['-v',str(private/'wrap2')+':'+wrap+'2:ro']
        pub2=docker('run','--rm','-i','--network','none','--entrypoint','node','-v',str(private/'wrap2')+':/run/secrets/de_slot_wrap:ro',server,'/enterprise/grant16.mjs','public',stdin=b'{}')
        assert pub2!=public;(home/(node_id+'.'+second+'.pub')).write_text(pub2)
    if monitor44:
        extras=['-e','DE_POOL_RELAY='+docker('inspect','-f','{{.Name}}',edge).lstrip('/'),'-e','DE_HOST_NAME=host44','-e','DE_HOST_OS=Ubuntu-24.04']
    if restore53 and not stage53:extras.extend(['-v',str(ROOT/'dist/rc53/volume.test')+':/volume.test:ro'])
    if crash53:extras.extend(['-v',str(ROOT/'dist/rc53/qa-switch-exit')+':/exit-node:ro'])
    agent=launch('node',*extras,'--user','0','--entrypoint','python3','--cap-drop','ALL','--security-opt','no-new-privileges','-v','/var/run/docker.sock:/var/run/docker.sock','-v',str(private/'wrap')+':'+wrap+':ro','-v',str(home/'ca')+':/ca:ro','-v',str(binaries/'rc6/de-node-rollback' if rc60 or ops7 else ROOT/'dist/rc53/de-node-inspect' if retention53 or inspect53 else ROOT/'dist/rc53/de-node-reconcile' if switch53 else ROOT/'dist/rc53/de-node-merge' if merge53 else ROOT/'dist/rc53/de-node-audit' if compare53 else ROOT/'dist/rc53/de-node-stage' if stage53 else ROOT/'dist/rc53/de-node-manual' if manual53 else ROOT/'dist/rc53/de-node' if audit53 else ROOT/'dist/rc51/de-node' if image51 or verify51 or batch52 else ROOT/'dist/rc44/de-node' if auto51 or monitor44 else ROOT/'dist/node20'/('de-node-rc42' if pool42 else 'de-node-rc4apply' if apply4 else 'de-node-rc4snap' if snap4 else 'de-node-rc4' if probe4 else 'de-node-kb27' if kb27 else 'de-node-life25' if life or load25 else 'de-node-claim23' if cutover else 'de-node-copy23' if copy23 else 'de-node-freeze23' if freeze else 'de-node-n2'))+':/node:ro',server,'-B','-c','import time;time.sleep(1800)' if soak or ops7 else 'import time;time.sleep(600)')
    config:dict=dict(network=tag,imageId=worker,socket='/var/run/docker.sock',slotWrapPath=wrap,env={'DE_INTERNAL_TOKEN':secrets.token_hex(32),'DE_IM_URL':'https://edge:8443','DE_IM_CA_B64':base64.b64encode((private/'edge.crt').read_bytes()).decode(),'DE_MODEL_URL':'http://host.docker.internal:11434','DE_LOCAL_MODELS':'qwen2.5:1.5b'},nanoCPUs=1000000000,memory=1073741824,pidsLimit=256)
    docker('exec',agent,'python3','-B','-c',"""import ssl,urllib.request as u,urllib.error,socket
try: socket.gethostbyname('im');raise AssertionError('IM should not be reachable directly')
except socket.gaierror:pass
try:u.urlopen('https://edge:8443/runtime/cli',context=ssl.create_default_context(cafile='/ca'),timeout=4);raise AssertionError('untrusted certificate')
except u.URLError as e:assert isinstance(e.reason,ssl.SSLCertVerificationError),e.reason
""")
    print('PASS separate networks, wrong CA denied',flush=True)
    packet=dict(invite={k:inv[k] for k in ('tenantId','nodeId','token')},policy=config)
    if pool42 and not auto42:
        docker('network','connect',tag+'-second',agent)
        docker('network','connect','--alias','edge',tag+'-second',edge)
        packet['policy.'+second]=dict(config,network=tag+'-second',slotWrapPath=wrap+'2',env=dict(config['env'],DE_INTERNAL_TOKEN=secrets.token_hex(32)))
    docker('exec','-i',agent,'python3','-B','-c',"import os,json,sys;os.umask(0o077);os.makedirs('/state',exist_ok=True);[json.dump(v,open('/state/'+k,'x')) for k,v in json.load(sys.stdin).items()]",stdin=json.dumps(packet).encode())
    def cycle():docker('exec',agent,'/node','-server','https://server:8080','-state','/state','-ca','/ca','-enroll','/state/invite','-policy','/state/policy','-once')
    cycle();row=scoped('nodeList')['nodes'][0];assert row['status']=='online';print('registered',row['report']['dockerStatus'],flush=True)
    args=dict(owner=member['id'],name='小黄' if collab else '动态员工',role='测试',nodeId=node_id,requestId=secrets.token_hex(16),modelName='qwen2.5:1.5b')
    if external:args.update(modelName='openai/gpt-6.2-sol',apiKey=synthetic if continuity60 else secrets.token_hex(32),dshWorkspace=True)
    def browser(check):
        inp=dict(url=url,ca=(home/'ca').read_text(),tenant=tenant,password=password,args=args,check=check)
        return json.loads(sp.check_output(['node','qa/validation/node20/onboard-ui.cjs'],cwd=ROOT,input=json.dumps(inp).encode(),timeout=50))
    if '--ui' in sys.argv:
        sent=browser(False);result=sent['result'];repeat=api('onboard',**sent['body'])
    else:result=scoped('onboard',**args);repeat=scoped('onboard',**args)
    key=result['id'];assert result['status']=='pending' and repeat['id']==key
    def state(want):
        cycle();rows=scoped('state')['employees'];assert len(rows)==1
        item=rows[0];print('worker',item['status'],item.get('taskStage'),item.get('taskError'),flush=True)
        assert item['status']==want and item['taskStage']==want
    state('running')
    if '--ui' in sys.argv:assert browser(True)['ok'];print('PASS real admin UI onset and receipt readback')
    ids=docker('ps','-q','--filter','label=de.node='+node_id).splitlines();assert len(ids)==1
    assert set(json.loads(docker('inspect','-f','{{json .NetworkSettings.Networks}}',ids[0])))=={tag}
    if monitor44:
        cycle();report=api('serverOverview');n,=report['nodes'];e,=n['employees']
        assert n['report']['hostName']=='host44' and n['report']['ready'] and n['status']=='online'
        assert e['instance']['id'].startswith(ids[0]) and e['instance']['state']=='running' and e['instance']['health']=='healthy' and e['instance']['image']==worker
        assert args['apiKey'] not in json.dumps(report);print('PASS live signed host + actual employee Docker health and pinned image, no grant leak');return
    docker('exec',ids[0],'python3','-B','-c',"""import ssl,urllib.request as u,os,base64
ctx=ssl.create_default_context(cadata=base64.b64decode(os.environ['DE_IM_CA_B64']).decode())
for endpoint,code in [('enroll',404),('sync',404),('api/auth/me',404),('runtime/cli',401)]:
 try:u.urlopen('https://edge:8443/'+endpoint,data=b'{}',context=ctx,timeout=4);raise AssertionError(endpoint)
 except u.HTTPError as ex:assert ex.code==code,(endpoint,ex.code)
""")
    print('PASS worker TLS, management routes hidden, anonymous CLI denied',flush=True)
    # Only the disposable member's locally issued session enters this IM container.
    if load25:
        import math
        actors=[];containers=[];volumes=[];samples=[];stats=[]
        def track(user,emp):
            actors.append(dict(owner=user['id'],id=emp,token=user['token'],marker=secrets.token_hex(8),count=0))
            found=docker('ps','-q','--filter','label=de.node='+node_id,'--filter','label=de.employee='+emp).splitlines()
            assert len(found)==1;containers.append(found[0]);healthy(found[0])
            volumes.append(docker('inspect','-f','{{range .Mounts}}{{if eq .Destination "/data"}}{{.Name}}{{end}}{{end}}',found[0]))
        track(member,key)
        for i in range(1,4):
            user=scoped('createMember',name='负责人'+str(i),department=dep)
            cycle();emp=scoped('onboard',**dict(args,name='员工'+str(i),owner=user['id'],requestId=secrets.token_hex(16)))['id']
            cycle();track(user,emp)
        assert len(set(volumes))==len(actors) and all(volumes)
        ledger={};timeline=[]
        def measure():
            rows=docker('stats','--no-stream','--format','{{.MemUsage}}|{{.CPUPerc}}',*containers).splitlines()
            assert len(rows)==len(actors);stats.append(rows)
            if soak:timeline.append(round(time.monotonic()-started,2))
        def phase(name,rounds):
            cycle()
            result=json.loads(docker('exec','-i',im,'node','/load25.cjs',stdin=json.dumps(dict(actors=actors,phase=name,rounds=rounds,soak=soak)).encode()))
            if soak:
                for actor,origins in zip(actors,result['origins'],strict=True):
                    assert len(origins)==rounds
                    for j,mid in enumerate(origins):
                        assert mid not in ledger
                        ledger[mid]=(actor['id'],actor['owner'],actor['marker']+'-'+name+str(j))
            for a,last in zip(actors,result['last']):
                a['last']=last
                if name!='recover':a['count']+=rounds
            if name!='recover':samples.extend(result['samples'])
            print('PASS',name,'unique questions',sum(a['count'] for a in actors),flush=True)
        started=time.monotonic()
        if soak:
            measure();phase('start',3);i=0
            while time.monotonic()-started<300 or i<12:
                phase('run'+str(i)+'x',4);measure();i+=1
                if time.monotonic()-started>900:raise TimeoutError('soak budget')
        else:
            measure();started=time.monotonic();phase('start',3)
            if inflight:
                phase('interrupt',1)
                for _ in range(25):
                    if docker('exec',model_fixture,'python3','-IB','-c',"import os;print(os.path.exists('/tmp/inflight-count'))")=='True':break
                    time.sleep(.4)
                else:raise AssertionError('model not entered')
                victim=containers[0]
                assert docker('inspect','-f','{{.HostConfig.RestartPolicy.Name}}',victim)=='unless-stopped'
                assert docker('inspect','-f','{{index .Config.Labels "de.node"}}',victim)==node_id
                # Only the direct child of docker-init, never an SDK subprocess or a host PID.
                crash=sp.run(['docker','exec',victim,'python3','-IB','-c',"""import os,signal,pathlib
    kids=pathlib.Path('/proc/1/task/1/children').read_text().split()
    pids=[int(pid) for pid in kids if int(pid)!=os.getpid() and b'worker16.py' in pathlib.Path('/proc',pid,'cmdline').read_bytes()]
    assert len(pids)==1 and pids[0]>1,(len(kids),len(pids));os.kill(pids[0],signal.SIGKILL)"""],capture_output=True,timeout=12)
                # Docker may terminate exec while tearing down the PID namespace. Verify the restart counter below.
                assert not crash.stderr or b"Traceback" not in crash.stderr,crash.stderr[-120:]
                for _ in range(35):
                    if int(docker('inspect','-f','{{.RestartCount}}',victim))==1:break
                    time.sleep(.5)
                else:raise AssertionError('no automatic restart')
                healthy(victim);print('PASS model entered, worker process killed, Docker automatic restart',flush=True)
                phase('recover',1);measure()
                assert docker('exec',model_fixture,'python3','-IB','-c',"print(open('/tmp/inflight-count').read())")=='1'
            else:
                docker('kill',containers[0]);assert docker('inspect','-f','{{.State.Status}}',containers[0])=='exited'
                phase('down',1);docker('start',containers[0]);healthy(containers[0]);phase('recover',1);measure()
            for i in range(6 if inflight else 3):
                phase('batch'+str(i),4)
                if inflight:measure()
        phase('final',2);measure();cycle()
        rows=scoped('state')['employees'];assert len(rows)==4 and all(r['status']=='running' for r in rows)
        for c,v in zip(containers,volumes):
            assert docker('inspect','-f','{{range .Mounts}}{{if eq .Destination "/data"}}{{.Name}}{{end}}{{end}}',c)==v
            assert docker('inspect','-f','{{.State.Health.Status}} {{.State.OOMKilled}}',c)=='healthy false'
        if soak:
            # Independent full readback; member history only exposes the latest 100 rows.
            sql="""SELECT json_build_array(a.employee,m.id,m.author_id,m.quoted_message_id,m.body)
                FROM messages m JOIN de16_agents a ON a.tenant=m.company_id AND a.direct=m.conversation_id
                ORDER BY m.conversation_id,m.sequence"""
            raw=docker('exec','--user','11001:11001',im,'/usr/lib/postgresql/16/bin/psql','-XAt','-h','/run/im','-U','im','-d','im_test','-v','ON_ERROR_STOP=1','-c',sql)
            seen=set();answered=set()
            for line in raw.splitlines():
                agentid,mid,author,quote,text=json.loads(line)
                if author==agentid:
                    assert quote in ledger and quote not in answered and ledger[quote][0]==agentid
                    assert text=='NODE-VERIFIED '+ledger[quote][2];answered.add(quote)
                else:
                    assert not quote and mid in ledger and mid not in seen and ledger[mid]==(agentid,author,text.removeprefix('NODE-PROBE '));seen.add(mid)
            assert seen==answered==set(ledger) and len(samples)==len(ledger)
            assert all(docker('inspect','-f','{{.RestartCount}}',c)=='0' for c in containers)
            report=dict(seconds=round(time.monotonic()-started,1),workers=len(actors),questions=len(seen),replies=len(answered),
                p95ms=sorted(samples)[math.ceil(.95*len(samples))-1],maxms=max(samples),samples=stats,timeline=timeline,worker=worker,im=im_image,server=server)
            report_path=ROOT/'dist/node20'/(tag+'-soak.json')
            with report_path.open('x',encoding='utf8') as f:json.dump(report,f)
            print('PASS full PostgreSQL readback',len(seen),'replies',len(answered),'seconds',report['seconds'],'P95ms',report['p95ms'],report_path.name);return
        samples.sort();print('PASS load25',json.dumps(dict(workers=len(actors),messages=sum(a['count'] for a in actors),onlineSamples=len(samples),onlineP95ms=samples[math.ceil(.95*len(samples))-1],elapsedSec=round(time.monotonic()-started,1),stats=stats)))
        return
    if pool42:
        if scope42:
            opts=scoped('serviceScope',id=key);assert opts['revision']==0 and opts['groups']
            rules=dict(all=False,departments=[dep],groups=[opts['groups'][0]['id']],members=[member['id']])
            saved=scoped('serviceScope',id=key,revision=0,rules=rules);assert saved['revision']==1 and saved['rules']==rules
            assert scoped('serviceScope',id=key)==saved
            for bad in (dict(rules,members=[owner2]),dict(rules,departments=[dep2]),dict(rules,groups=['foreign'])):
                try:scoped('serviceScope',id=key,revision=1,rules=bad)
                except RuntimeError as ex:assert 'FORBIDDEN' in str(ex),str(ex)
                else:raise AssertionError('cross-tenant accepted')
            assert scoped('serviceScope',id=key)==saved
            print('PASS scope admin API, readback and foreign department/member/group refusal');return
        assert other('state')['dynamicOnly'] and not other('state')['deploymentNodes']
        second_args=dict(args,owner=owner2,apiKey=secrets.token_hex(32),requestId=secrets.token_hex(16));second_args.pop('nodeId')
        try:other('onboard',**second_args)
        except RuntimeError as e:assert 'NODE_UNASSIGNED' in str(e),str(e)
        else:raise AssertionError('unassigned accepted')
        assert len(api('state')['serverPool'])==1
        cycle();payload=dict(url=url,ca=(home/'ca').read_text(),tenant=second,password=password,args=second_args)
        def browser42():return json.loads(sp.check_output(['node','qa/validation/node20/pool42.cjs'],cwd=ROOT,input=json.dumps(payload).encode(),timeout=55))
        if auto42:
            payload['prepare']=True;assert browser42()['pending']
            assert not other('state')['deploymentNodes']
            cycle();info=api('state')['serverPool'][0];assert info['jobs'][second]=='ready',info['jobs'].get(second)
            assert second in info['grants'];payload['prepared']=True
            assert not (home/(node_id+'.'+second+'.pub')).exists()
            print('PASS automatic network, volume, policy, signed recipient, grant',flush=True)
        e2=browser42()['id'];assert other('state')['deploymentNodes'][0]['id']==node_id;cycle()
        r,=other('state')['employees'];assert r['id']==e2 and r['status']=='running', (r['status'],r.get('taskError'))
        payload['check']=True;assert browser42()['ok'];print('PASS Chrome pool grant and auto-onboard, running readback')
        def cid_for(t):
            v,=docker('ps','-q','--filter','label=de.node='+node_id,'--filter','label=de.tenant='+t).splitlines();return v
        first,second_id=cid_for(tenant),cid_for(second);assert first!=second_id
        def inspect(c):
            obj=json.loads(docker('inspect',c))[0];return obj['HostConfig']['NetworkMode'],{m['Destination']:m['Source'] for m in obj['Mounts']},obj['State']['StartedAt']
        left,right=inspect(first),inspect(second_id)
        assert left[0]!=right[0] and set(left[1].values()).isdisjoint(right[1].values())
        if shared52:
            a,b=secrets.token_hex(16),secrets.token_hex(16)
            other('checkUpgrade',requestId=secrets.token_hex(16),version='rc3',id=e2)
            scoped('batchUpgrade',requestId=a,version='rc3',ids=[key])
            waiting=scoped('state');assert waiting['batch52']['waiting'] and not waiting['employees'][0].get('rollout')
            assert inspect(first)==left and inspect(second_id)==right
            cycle();assert scoped('state')['batch52']['current']=='checking'
            print('PASS manual first, other tenant queued without side effects, released on receipt')
            try:other('checkUpgrade',requestId=secrets.token_hex(16),version='rc3',id=e2)
            except RuntimeError as exc:assert 'NODE_BUSY' in str(exc),str(exc)
            else:raise AssertionError('manual conflict accepted')
            other('batchUpgrade',requestId=b,version='rc3',ids=[e2])
            for _ in range(5):
                state2=other('state');assert state2['batch52']['waiting'] and not state2['employees'][0].get('rollout')
                assert [item['requestId'] for item in state2['batchHistory']]==[b] and inspect(second_id)==right
                cycle()
            assert scoped('state')['batch52']['stage']=='done'
            assert other('state')['batch52']['current']=='checking'
            for _ in range(5):cycle()
            assert other('state')['batch52']['stage']=='done'
            assert [item['requestId'] for item in scoped('state')['batchHistory']]==[a]
            for company in (tenant,second):assert docker('inspect','-f','{{.Image}}',cid_for(company))==catalog['rc3']
            assert inspect(cid_for(tenant))[0]!=inspect(cid_for(second))[0]
            print('PASS shared node, manual conflict denied, isolated histories, second waited then upgraded');return
        if auto42:
            docker('network','disconnect',right[0],agent);docker('network','disconnect',right[0],edge)
            cycle()
            members=json.loads(docker('network','inspect',right[0]))[0]['Containers']
            assert agent in members and edge in members,'tenant bridge lost after reconnect'
            print('PASS reattached node and runtime relay; original volume unchanged')
        other('pause',id=e2);cycle();assert other('state')['employees'][0]['status']=='paused'
        assert scoped('state')['employees'][0]['status']=='running' and inspect(first)==left
        other('resume',id=e2);cycle();assert other('state')['employees'][0]['status']=='running'
        assert inspect(second_id)==right
        print('PASS one node, two tenants, independent sealed grants, auto placement, different networks and volumes, pause/resume isolation');return
    if probe4 and not close4:
        def identity():
            info=json.loads(docker('inspect',ids[0]))[0]
            return (info['Id'],info['Image'],info['State']['StartedAt'],sorted(info['Mounts'],key=lambda mount:mount['Destination']))
        before=identity()
        def check(version,rid):return scoped('checkUpgrade',id=key,version=version,requestId=rid)
        for version in ('current','arbitrary'):
            try:check(version,secrets.token_hex(16))
            except RuntimeError as err:assert 'VERSION_' in str(err)
            else:raise AssertionError('invalid version accepted')
        for version,error in [('missing','TARGET_MISSING'),('wrong','TARGET_INCOMPATIBLE'),('rc3','')]:
            rid=secrets.token_hex(16);job=check(version,rid);assert check(version,rid)==job
            assert scoped('state')['employees'][0]['upgradeCheck']['status']=='pending'
            cycle();e=scoped('state')['employees'][0];result=e['upgradeCheck']
            assert result==dict(taskId=job['taskId'],version=version,status='failed' if error else 'ready',error=error),result
            assert e['status']=='running' and e['workerImage']==worker and before==identity()
            print('PASS signed upgrade preflight',version,result['status'],result['error'],flush=True)
    def chat(op,recipient=key,**kw):
        script="""const b=JSON.parse(require('fs').readFileSync(0,'utf8'));fetch('http://127.0.0.1:8080/member/'+b.op,{method:'POST',body:JSON.stringify(b.data),headers:{authorization:'Bearer '+b.key,'content-type':'application/json'}}).then(async r=>{if(!r.ok)throw Error('IM '+r.status);console.log(JSON.stringify(await r.json()))})"""
        credential=member['token']
        if group25 or maint7:
            msg=subject+'.'+revision+'.'+str(int(time.time()))
            credential=msg+'.'+hmac.new(env['DE_IM_SIGNING_KEY'].encode(),(msg+'.'+op).encode(),'sha256').hexdigest()
        return json.loads(docker('exec','-i',im,'node','-e',script,stdin=json.dumps(dict(op=op,key=credential,data=dict(employee=recipient,**kw))).encode()))
    if group25 or maint7:
        import hashlib,hmac
        peer_id=scoped('createMember',name='同事',department=dep)['id']
        assert scoped('bindWey',id=member['id'],orgId='OrgQA',userId='OwnerQA')['sync']=='synced'
        subject=hashlib.sha256(b'wey:OrgQA:OwnerQA').hexdigest()
        revision='init'
        revision=chat('me')['revision']
        def native(path,body=None):
            op='POST' if body is not None else 'GET'
            msg=subject+'.'+revision+'.'+str(int(time.time()))
            token=msg+'.'+hmac.new(env['DE_IM_SIGNING_KEY'].encode(),(msg+'.api').encode(),'sha256').hexdigest()
            if path=='/sync':token=env['DE_INTERNAL_TOKEN']
            script="""const a=JSON.parse(require('fs').readFileSync(0,'utf8'));fetch(a.url,{method:a.op,headers:{'Authorization':'Bearer '+a.token,'Content-Type':'application/json'},body:a.body?JSON.stringify(a.body):undefined}).then(async r=>{if(!r.ok)throw Error('HTTP '+r.status);console.log(JSON.stringify(await r.json()))})"""
            url='http://127.0.0.1:'+('8080' if path=='/sync' else '8090')+path
            return json.loads(docker('exec','-i',im,'node','-e',script,stdin=json.dumps(dict(url=url,op=op,body=body,token=token)).encode()))
        room=native('/api/conversations',dict(title='QA',members=[key,peer_id]))['id']
        room_path='/api/conversations/'+room
    if close4:
        def read(worker):
            return json.loads(docker('exec',worker,'python3','-IB','-c','''import json,sqlite3,pathlib,hashlib
folder=pathlib.Path('/data/employee');memory=folder/'dsh-state'/'memos'
def rows(f,sql):
 with sqlite3.connect(f.as_uri()+'?mode=ro',uri=True) as d:return d.execute(sql).fetchall()
ledger=folder/'requests.sqlite'
receipts=rows(ledger,'select c.mid,c.reserved,r.incoming,r.outgoing from claims c left join receipts16 r on c.mid=r.mid order by c.rowid')
traces=[row for f in memory.rglob('memory.db') for row in rows(f,'select session_id,length(vec_summary),ts from traces order by ts')]
jobs=[row for f in memory.glob('*.sqlite') for row in rows(f,'select mid,question is null,failures from jobs order by stamp')]
print(json.dumps(dict(receipts=receipts,traces=traces,jobs=jobs,inbox=rows(ledger,'select mid from direct_inbox order by rowid'))))'''))
        def click(step):
            cycle()
            payload=dict(url=url,ca=(home/'ca').read_text(),tenant=tenant,password=password,args=args,id=key,step=step)
            result=sp.check_output(['node','qa/validation/node20/upgrade-ui.cjs'],cwd=ROOT,input=json.dumps(payload).encode(),timeout=60)
            print('PASS real admin click',step,flush=True);return json.loads(result)
        def row():return next(x for x in scoped('state')['employees'] if x['id']==key)
        def active(e):
            found=docker('ps','-q','--filter','label=de.node='+node_id,'--filter','label=de.employee='+e).splitlines()
            assert len(found)==1;return found[0]
        def observe(c):
            info=json.loads(docker('inspect',c))[0]
            mounts=sorted(info['Mounts'],key=lambda m:m['Destination'])
            return [info['Id'],info['State']['StartedAt'],info['Image'],mounts,info['RestartCount']]

        def turn(e,text):
            mid=chat('send',recipient=e,text=text)['id']
            for _ in range(65):
                replies=[x for x in chat('history',recipient=e)['rows'] if x['quote']==mid]
                if replies:break
                time.sleep(.6)
            assert len(replies)==1 and replies[0]['author']==e
            return replies[0]['body']
        original=ids[0];initial_obs=observe(original);secret='HT'+secrets.token_hex(6).upper()
        assert turn(key,'请记住：海棠项目的验收代号是'+secret+'。请回复已记录。')=='已记录'
        for _ in range(40):
            baseline=read(original)
            if baseline['traces'] and baseline['jobs'] and baseline['jobs'][0][1:]==[1,0]:break
            time.sleep(.5)
        assert baseline['traces'][0][1]==4096 and baseline['jobs'][0][1:]==[1,0]
        docker('exec',original,'python3','-IB','-c',"open('/data/employee/files/rc4.txt','x').write('workspace-rc4')")
        cycle();other=scoped('onboard',**dict(args,name='同事乙',role='复核',requestId=secrets.token_hex(16)))['id'];cycle()
        second=active(other);before=observe(second)
        if schedule53:
            assert not row()['schedule53']['enabled']
            saved=click('schedule');due=saved['nextDue'];assert 0<due-time.time()<100 and row()['schedule53']==saved
            try:scoped('backupSchedule',id=key,revision=0,enabled=False,weekday=-1,at='00:00')
            except RuntimeError as exc:assert 'STALE' in str(exc)
            else:raise AssertionError('stale edit accepted')
            docker('stop','-t','2',cid);time.sleep(max(0,due+2-time.time()))
            docker('start',cid);healthy(cid);url='https://'+docker('port',cid,'8080/tcp');session=''
            session=api('login',username='admin',password=password)['session']
            for _ in range(42):
                cycle();data=row()
                if data['schedule53'].get('lastStage')=='done':break
                time.sleep(2)
            info=data['schedule53'];assert info['lastStage']=='done' and info['nextDue']==due+86400,info
            assert data['status']=='running' and data['rollout']['scheduled'] and len(data['snapshots53'])==1 and data['snapshots53'][0]['scheduled']
            assert active(key)==original and observe(original)[2:4]==initial_obs[2:4] and observe(second)==before
            disabled=click('disable');assert not disabled['enabled'] and disabled['nextDue'] is None
            cycle();assert len(row()['snapshots53'])==1 and not row()['schedule53']['enabled']
            print('PASS real missed deadline, restart, one scheduled snapshot, original worker running, disable and stale refusal');return
        if manual53:
            for attempt,expected in enumerate(('paused',) if ops7 else ('running','running' if live53 else 'paused')):
                if ops7:
                    def advance(ticket,expected):
                        for _ in range(12):
                            data=row();job=data['rollout']
                            assert job['request']==ticket['requestId'],job
                            if job['stage']==expected:return data
                            assert job['stage'] not in ('failed','blocked','rolledBack'),job
                            cycle()
                        raise AssertionError(job)
                    def backup7():
                        ticket=click('backup');data=advance(ticket,'done');snap=data['snapshots53'][0]
                        assert snap['source']==snap['target']==data['workerImage'] and data['status']=='running'
                        click('audit');cycle();assert row()['snapshots53'][0]['validation']=='verified'
                        return snap['taskId']
                    pre=backup7();assert read(original)==baseline
                    print('PASS verified pre-upgrade backup',pre)
                    upgraded=advance(click('auto'),'done');candidate=active(key)
                    assert candidate!=original and upgraded['workerImage']==catalog['rc3'] and upgraded['status']=='running'
                    assert read(candidate)==baseline and observe(second)==before
                    try:scoped('restoreProtect',id=key,snapshot=pre,requestId=secrets.token_hex(16))
                    except RuntimeError as err:assert 'VERSION_CONFLICT' in str(err),err
                    else:raise AssertionError('foreign image snapshot accepted')
                    print('PASS upgrade preserved ledger and memory; old image restore refused',original,candidate)
                    original=candidate;worker=catalog['rc3'];initial_obs=observe(original)
                    src=backup7();assert src!=pre and read(original)==baseline
                    pending=chat('send',text='请确认升级后的工作记录')['id']
                    for _ in range(60):
                        data=read(original)
                        if len(data['traces'])>len(baseline['traces']) and any(x[:2]==[pending,1] for x in data['jobs']):break
                        time.sleep(.6)
                    assert len(data['traces'])>len(baseline['traces']) and len(data['receipts'])>len(baseline['receipts'])
                    assert sum(r['quote']==pending and r['author']==key for r in chat('history')['rows'])==1
                    docker('exec',original,'python3','-IB','-c',"open('/data/employee/files/new.txt','x').write('after-backup')")
                    click('pause');cycle();assert row()['status']=='paused'
                    ticket=click('protect');data=advance(ticket,'done');latest=data['snapshots53'][0];expected='paused'
                    assert data['rollout']['restoreSource']==src and data['rollout']['protection']==latest['taskId']!=src
                    print('PASS post-upgrade history and live increment protected',src,latest['taskId'])
                else:
                    assert not scoped('state').get('versionCatalog')
                    if expected=='paused':scoped('pause',id=key);cycle()
                    if protect53 and attempt:
                        src=row()['snapshots53'][0]['taskId']
                        try:scoped('restoreProtect',id=other,snapshot=src,requestId=secrets.token_hex(16))
                        except RuntimeError as exc:assert 'NOT_FOUND' in str(exc),str(exc)
                        else:raise AssertionError('foreign snapshot admitted')
                        docker('exec',original,'python3','-IB','-c',"open('/data/employee/files/new.txt','x').write('after-backup')")
                        def flip():docker('exec',agent,'python3','-IB','-c',"from pathlib import Path;p,=Path('/state').glob('snapshot-*.sealed');f=p.open('r+b');v=f.read(1)[0];f.seek(0);f.write(bytes([v^1]));f.close()")
                        stable=observe(original);flip();click('protect');cycle();failed=row()['rollout']
                        assert failed['stage']=='failed' and failed['error']=='SNAPSHOT_INVALID' and observe(original)==stable and len(row()['snapshots53'])==1,failed
                        print('PASS foreign refused and corrupted history refused before container stop');flip()
                    assert row()['status']==expected
                    if protect53 and attempt:
                        ticket=click('protect');assert scoped('restoreProtect',id=key,snapshot=src,requestId=ticket['requestId'])==ticket
                        cycle();assert row()['rollout']['stage']==('pausing' if live53 else 'snapshot')
                    else:
                        ticket=click('backup');assert ticket['requestId']
                        assert scoped('manualBackup',id=key,requestId=ticket['requestId'])==ticket
                    if expected=='running':
                        cycle();assert row()['status']=='paused'
                        pending=chat('send',text='维护期间的消息')['id']
                    cycle()
                    if expected=='running':cycle()
                    data=row();assert data['rollout']['stage']=='done' and data['status']==expected,data['rollout']
                    assert len(data['snapshots53'])==attempt+1
                    latest=data['snapshots53'][0];assert latest['source']==latest['target']==worker
                    assert not data.get('upgrade') and active(key)==original and observe(original)[2:4]==initial_obs[2:4] and observe(second)==before
                    docker('exec',original,'python3','-IB','-c',"assert open('/data/employee/files/rc4.txt').read()=='workspace-rc4'")
                    click('audit');cycle();assert row()['snapshots53'][0]['validation']=='verified'
                    if expected=='running':
                        for _ in range(55):
                            replies=[x for x in chat('history')['rows'] if x['quote']==pending and x['author']==key]
                            if replies:break
                            time.sleep(.6)
                        assert len(replies)==1
                    print('PASS no catalog, dedup, same container/image/volume, peer unchanged, signed backup verified:',expected)
                    if live53 and attempt:
                        assert data['rollout']['restoreSource']==src and data['rollout']['protection']==latest['taskId']!=src
                        assert len([x for x in chat('history')['rows'] if x['quote']==pending and x['author']==key])==1
                        print('PASS running source resumed, exactly one maintenance reply after verification, no cutover')
                    if retention53 and expected=='paused':
                        def fingerprint():return docker('exec',agent,'python3','-IB','-c',"from pathlib import Path;import hashlib;print(sorted(hashlib.sha256(p.read_bytes()).hexdigest() for p in Path('/state').glob('snapshot-*.sealed')))")
                        frozen=fingerprint();assert len(json.loads(frozen.replace(chr(39),chr(34))))==2
                        assert row()['retention53']['days']==0
                        settings=click('retention');assert settings==dict(days=7,keep=2,revision=1)
                        try:scoped('retentionSave',id=key,days=1,keep=1,revision=0)
                        except RuntimeError as exc:assert 'STALE' in str(exc)
                        else:raise AssertionError('stale policy accepted')
                        preview=click('preview');assert preview['total']==2 and preview['candidates']==0
                        assert {x['taskId'] for x in preview['items'] if x['reason']=='protected'}=={src,latest['taskId']}
                        assert fingerprint()==frozen and observe(second)==before
                        print('PASS retention default, saved revision, stale denial, both restore dependencies protected, unchanged files');return
                if restore53 and expected=='paused':
                    if protect53:
                        assert data['rollout']['restoreSource']==src and data['rollout']['protection']==latest['taskId']!=src
                    source=json.loads(docker('inspect',original))[0]
                    if stage53:
                        prior=observe(original);req=data['rollout']['request']
                        try:scoped('restoreStage',id=key,requestId='0'*32)
                        except RuntimeError as exc:assert 'STALE' in str(exc)
                        else:raise AssertionError('wrong protection accepted')
                        accepted=click('stage');assert accepted['status']=='pending'
                        assert scoped('restoreStage',id=key,requestId=req)==accepted
                        cycle();ack=row()['rollout']['restoreStage'];assert ack['status']=='verified',ack
                        assert observe(original)==prior and ack['candidate']!=source['Id']
                        assert scoped('restoreStage',id=key,requestId=req)['taskId']==accepted['taskId']
                        click('staged')
                    else:
                        result=docker('exec','-e','DE_QA53=isolated','-e','QA_EMPLOYEE='+key,'-e','QA_ASSIGNMENT='+source['Config']['Labels']['de.assignment'],'-e','QA_SOURCE='+source['Id'],'-e','QA_SNAPSHOT='+latest['taskId'],agent,'/volume.test','-test.run','^TestBackupVolume53$','-test.v')
                        assert 'PASS authenticated import' in result,result
                    target,=docker('ps','-aq','--filter','label=de.node='+node_id,'--filter','label=de.employee='+key,'--filter','status=created').splitlines()
                    restored=json.loads(docker('inspect',target))[0]
                    def volume(item):return next(m['Name'] for m in item['Mounts'] if m['Destination']=='/data')
                    assert volume(source)!=volume(restored) and restored['HostConfig']['RestartPolicy']['Name']=='no'
                    reader=docker('run','--rm','-d','--network','none','--read-only','--cap-drop','ALL','-v',volume(restored)+':/data:ro','--entrypoint','python3',worker,'-IB','-c','import time;time.sleep(120)')
                    try:
                        if stage53:
                            assert restored['Id']==ack['candidate']
                            docker('exec',reader,'python3','-IB','-c',"from pathlib import Path;assert not Path('/data/employee/files/new.txt').exists()")
                            docker('exec',original,'python3','-IB','-c',"assert open('/data/employee/files/new.txt').read()=='after-backup'")
                            print('PASS selected historical data without new file, active volume retains delta, same receipt replayed')
                        elif protect53:
                            docker('exec',reader,'python3','-IB','-c',"assert open('/data/employee/files/new.txt').read()=='after-backup'")
                            print('PASS protected post-backup delta read from distinct isolated volume')
                        copy=read(reader);assert copy['receipts'] and copy['traces']
                        if stage53:assert copy['receipts']==baseline['receipts'] and copy['traces']==baseline['traces']
                        else:assert copy==read(original)
                        docker('exec',reader,'python3','-IB','-c',"assert open('/data/employee/files/rc4.txt').read()=='workspace-rc4'")
                    finally:docker('stop','-t','1',reader)
                    assert active(key)==original and docker('inspect','-f','{{.State.Status}}',target)=='created' and observe(second)==before
                    print('PASS isolated volume manifest, workspace, ledger, MemOS and inactive instance')
                    if compare53:
                        def compare():
                            ticket=click('compare');cycle();result=row()['rollout']['restoreStage']['audit']
                            assert result['taskId']==ticket['taskId'] and observe(original)==prior and observe(second)==before
                            assert docker('inspect','-f','{{.State.Status}}',target)=='created'
                            return result
                        first=compare();print('prior IM state:',first['status'],first['error'])
                        if merge53:
                            assert first['error'] in ('LEDGER_DRIFT','CURSOR_DRIFT'),first
                            if '--merge53-drift' in sys.argv:
                                docker('exec',original,'python3','-IB','-c',"open('/data/employee/files/late.txt','x').write('late')")
                            merged=click('merge');cycle();result=row()['rollout']['restoreStage']['merge']
                            assert result['taskId']==merged['taskId'] and observe(original)==prior and observe(second)==before
                            assert scoped('restoreMerge',id=key,requestId=req)['taskId']==merged['taskId']
                            if '--merge53-drift' in sys.argv:
                                assert result['error']=='SOURCE_CHANGED' and not result['candidate'],result
                                print('PASS late change refused before import');return
                            assert result['status']=='verified',result
                            item=json.loads(docker('inspect',result['candidate']))[0]
                            assert item['State']['Status']=='created' and item['HostConfig']['RestartPolicy']['Name']=='no'
                            assert len({volume(item),volume(source),volume(restored)})==3
                            current=read(original);assert current['receipts']!=copy['receipts']
                            reader=docker('run','--rm','-d','--network','none','--read-only','--cap-drop','ALL','-v',volume(item)+':/data:ro','--entrypoint','python3',worker,'-IB','-c','import time;time.sleep(120)')
                            try:
                                observed=read(reader)
                                assert all(observed[k]==current[k] for k in ('receipts','jobs','inbox')) and observed['traces']==copy['traces']
                                def ctl(x):return docker('exec',x,'python3','-IB','-c',"import hashlib;print(hashlib.sha256(open('/data/control.json','rb').read()).hexdigest())")
                                assert ctl(original)==ctl(reader)
                                docker('exec',reader,'python3','-IB','-c',"from pathlib import Path;p=Path('/data/employee/files');assert (p/'rc4.txt').read_text()=='workspace-rc4' and not (p/'new.txt').exists()")
                            finally:docker('stop','-t','1',reader)
                            click('merged');print('PASS three volumes, historic files and memory, current control, claims, inbox and outbox, inactive')
                            if not switch53:return
                            drift='--switch53-drift' in sys.argv
                            if drift:docker('exec',original,'python3','-IB','-c',"open('/data/employee/files/late-switch.txt','x').write('late')")
                            backlog53=chat('send',text='接管期间的新留言')['id']
                            if maint7:
                                route7=room_path+'/messages'
                                queued7=native(route7,dict(clientId=secrets.token_hex(12),body='@'+key+' 接管后请确认收到'))['id']
                                def replies7():return [r for r in native(route7) if r.get('quotedMessageId')==queued7 and r['authorId']==key]
                                assert not replies7()
                            started=click('switch');assert started['status']=='pending'
                            if revoked53:
                                proof=docker('exec','-i',im,'node','-e',"""const data=require('fs').readFileSync(0);fetch('http://127.0.0.1:8080/retire',{method:'POST',body:data,headers:{'Content-Type':'application/json',Authorization:'Bearer '+process.env.DE_INTERNAL_TOKEN}}).then(async r=>console.log(r.status,(await r.json()).ok))""",stdin=json.dumps(dict(tenant=tenant,employee=key)).encode())
                                assert proof=='200 true',proof
                                cycle();sw=row()['rollout']['restoreStage']['switch']
                                assert sw['error']=='IM_REVOKED' and observe(original)==prior and observe(second)==before,sw
                                assert docker('inspect','-f','{{.State.Status}}',result['candidate'])=='created'
                                click('revoked53');print('PASS IM retired after confirmation, delivery denied before source stop');return
                            if health53:
                                from concurrent.futures import ThreadPoolExecutor
                                with ThreadPoolExecutor(1) as pool:
                                    future=pool.submit(cycle)
                                    for _ in range(200):
                                        if future.done():break
                                        if docker('inspect','-f','{{.State.Running}}',result['candidate'])=='true':
                                            docker('exec',result['candidate'],'python3','-c',"open('/tmp/qa-unhealthy','x').close()")
                                            break
                                        time.sleep(.2)
                                    future.result()
                                health=json.loads(docker('inspect',result['candidate']))[0]['State']['Health']
                                assert any(probe['ExitCode']==53 for probe in health['Log']),health['Status']
                                print('PASS candidate Docker health probe failed with exit 53')
                            if crash53:
                                p=sp.run(['docker','exec','-e','QA_SWITCH_EXIT='+crash53,agent,'/exit-node','-server','https://server:8080','-state','/state','-ca','/ca','-enroll','/state/invite','-policy','/state/policy','-once'],env=env,capture_output=True,timeout=210)
                                assert p.returncode==83,p.returncode
                                assert row()['rollout']['restoreStage']['switch']['status']=='pending'
                                assert active(key)==result['candidate'][:12]
                                after_start=observe(result['candidate']);docker('restart','-t','1',agent)
                                print('PASS QA exit 83',crash53,'pin, source stopped, candidate only, receipt pending')
                            if inspect53:
                                def journal53(mode):
                                    docker('exec',agent,'python3','-IB','-c',"from pathlib import Path;p,=Path('/state').glob('*.switch');p.chmod("+mode+")")
                                journal53('0o644')
                            if not health53:cycle()
                            postrow=row();sw=postrow['rollout']['restoreStage']['switch']
                            if inspect53:
                                assert sw['error']=='SWITCH_UNKNOWN',sw
                                snap_before=[observe(x) for x in (original,result['candidate'],second)]
                                try:scoped('resume',id=key)
                                except RuntimeError as exc:assert 'NODE_BUSY' in str(exc),str(exc)
                                else:raise AssertionError('resume bypass')
                                first=click('inspect53');cycle();unknown=row()['rollout']['restoreStage']['switch']
                                assert unknown['taskId']==first['taskId'] and unknown['error']=='SWITCH_UNKNOWN',unknown
                                assert snap_before==[observe(x) for x in (original,result['candidate'],second)]
                                print('PASS uncertain status locked; first read-only inspection refused untrusted journal')
                                journal53('0o600');retry=click('inspect53');cycle();postrow=row();sw=postrow['rollout']['restoreStage']['switch']
                                assert retry['taskId']!=first['taskId'] and sw['taskId']==retry['taskId']
                                assert snap_before==[observe(x) for x in (original,result['candidate'],second)]
                                print('PASS signed inspection resolved after journal restored; no restarts or volume changes')
                            if health53 or crash53=='before':
                                assert sw['error']=='ROLLED_BACK' and postrow['status']=='paused',sw
                                assert docker('inspect','-f','{{.State.Status}} {{.HostConfig.RestartPolicy.Name}}',result['candidate'])=='exited no'
                                assert active(key)==original and observe(second)==before
                                click('rollbackResume');cycle();assert row()['status']=='running'
                                for _ in range(60):
                                    rows=chat('history')['rows']
                                    if any(m['quote']==backlog53 and m['author']==key for m in rows):break
                                    time.sleep(.6)
                                for mid53 in (pending,backlog53):assert sum(m['quote']==mid53 and m['author']==key for m in rows)==1
                                docker('exec',original,'python3','-IB','-c',"assert open('/data/employee/files/new.txt').read()=='after-backup'")
                                print('PASS fenced candidate, original data preserved, Chrome resume and single reply');return
                            if crash53=='after':assert observe(result['candidate'])==after_start
                            if drift:
                                assert sw['error']=='SOURCE_CHANGED' and observe(original)==prior,sw
                                assert docker('inspect','-f','{{.State.Status}}',result['candidate'])=='created'
                                print('PASS drift after merge refused before source stop');return
                            assert sw['status']=='paused' and sw['container']==result['candidate'] and postrow['status']=='paused',sw
                            assert docker('inspect','-f','{{.State.Status}} {{.HostConfig.RestartPolicy.Name}}',original)=='exited no'
                            assert active(key)==result['candidate'][:12] and observe(second)==before
                            print('PASS pinned merged container paused and original stopped')
                            click('switchResume');cycle();assert row()['status']=='running',row().get('taskError')
                            for _ in range(60):
                                history53=chat('history')['rows']
                                if any(x['author']==key and x['quote']==backlog53 for x in history53):break
                                time.sleep(.6)
                            for mid53 in [pending,backlog53]:assert len([x for x in history53 if x['author']==key and x['quote']==mid53])==1
                            if maint7:
                                for _ in range(45):
                                    if replies7():break
                                    time.sleep(.6)
                                assert len(replies7())==1,'maintenance dropped group backlog'
                                print('PASS maintenance resumed DM and custom group',backlog53,queued7)
                            assert turn(key,'海棠项目的验收代号是什么？请只回复代号。')==secret
                            assert observe(second)==before and active(key)==result['candidate'][:12]
                            print('PASS Chrome resume, prior reply not replayed, backlog once, original DM and memory');return
                        docker('exec',original,'python3','-IB','-c',"open('/data/employee/files/post-protection.txt','x').write('later')")
                        changed=compare();assert changed['error']=='SOURCE_CHANGED',changed
                        click('blocked53');assert first['error'] in ('LEDGER_DRIFT','CURSOR_DRIFT'),first
                        print('PASS stale IM state and post-protection change both denied, historical candidate never started')
            return
        if batch52:
            third=scoped('onboard',**dict(args,name='同事丙',role='校验',requestId=secrets.token_hex(16)))['id'];cycle()
            ids52=[key,other,third];untouched=observe(active(third))
            def batch_click(step):
                payload=dict(url=url,ca=(home/'ca').read_text(),tenant=tenant,password=password,ids=ids52,step=step)
                sp.run(['node','qa/validation/node20/batch52.cjs'],cwd=ROOT,input=json.dumps(payload).encode(),timeout=60,check=True)
                return scoped('state')['batch52']
            first=batch_click('start');assert first['ids']==ids52
            if restart52:
                for _ in range(3):cycle()
                saved=scoped('state')['batch52'];assert saved['current']=='switching',saved
                started=docker('inspect','-f','{{.State.StartedAt}}',cid)
                docker('restart',cid);healthy(cid)
                assert docker('inspect','-f','{{.State.StartedAt}}',cid)!=started
                url='https://'+docker('port',cid,'8080/tcp');session=''
                session=api('login',username='admin',password=password)['session']
                assert scoped('state')['batch52']==saved
                for _ in range(15):
                    cycle();final=scoped('state')['batch52']
                    if final['stage']!='running':break
                assert final['requestId']==first['requestId'] and final['stage']=='done' and final['completed']==3,final
                assert all(observe(active(e))[2]==catalog['rc3'] for e in ids52)
                script='import sqlite3;db=sqlite3.connect("file:/data/fleet.sqlite?mode=ro",uri=True);assert db.execute("SELECT count(*),count(distinct employee) FROM rollouts51").fetchone()==(3,3);assert db.execute("SELECT count(*) FROM upgrades20").fetchone()==(3,)'
                docker('exec',cid,'python3','-IB','-c',script)
                batch_click('done');print('PASS restart during switching, 3/3 pinned containers, exactly three persisted upgrades');return
            if cancel52:
                assert batch_click('cancel')['stage']=='cancelling'
                for _ in range(6):cycle()
                final=batch_click('cancelled');assert final['completed']==1 and final['stage']=='cancelled',final
                assert observe(active(key))[2]==catalog['rc3'] and observe(second)==before and observe(active(third))==untouched
                print('PASS cancel during canary, first finished, two untouched');return
            assert batch_click('pause')['stage']=='paused'
            for _ in range(5):cycle()
            saved=scoped('state')['batch52'];assert saved['completed']==1 and saved['stage']=='paused',saved
            assert observe(active(key))[2]==catalog['rc3'] and observe(second)==before and observe(active(third))==untouched
            scoped('revokeModel',id=other);cycle()
            final=batch_click('resume');assert final['completed']==1 and final['stage']=='failed',final
            assert final['requestId']==first['requestId'] and final['error']=='FORBIDDEN',final
            cycle();people={e['id']:e for e in scoped('state')['employees']}
            assert people[other]['modelGrant']=='revoked' and not people[other].get('rollout')
            assert not people[third].get('rollout') and observe(active(third))==untouched
            assert observe(active(key))[2]==catalog['rc3']
            print('PASS first upgraded, second denied after revoke, third unchanged, progress 1/3')
            if retry52:
                good=observe(active(key))
                try:scoped('batchRetry',parent=first['requestId'],requestId=secrets.token_hex(16))
                except RuntimeError as exc:assert 'FORBIDDEN' in str(exc)
                else:raise AssertionError('revoked retry accepted')
                scoped('grantModel',id=other);cycle()
                retry=batch_click('retry');assert retry['ids']==ids52[1:]
                for _ in range(11):
                    cycle();fresh=scoped('state')
                    if fresh['batch52']['stage']=='done':break
                new,prior=fresh['batchHistory'];assert new['retryOf']==prior['requestId']==first['requestId']
                assert new['completed']==2 and new['stage']=='done' and prior['completed']==1 and prior['stage']=='failed',fresh['batch52']
                assert observe(active(key))==good and all(observe(active(e))[2]==catalog['rc3'] for e in ids52)
                batch_click('history');print('PASS retry 2/2 only, revoked denied, original 1/3 preserved, first unchanged')
            return
        if auto51:
            ticket=click('auto');assert ticket['requestId']
            try:scoped('pause',id=key)
            except RuntimeError as exc:assert 'NODE_BUSY' in str(exc)
            else:raise AssertionError('manual pause bypass')
            if verify51:
                for expected in ('pausing','snapshot','blocked'):
                    cycle();assert row()['rollout']['stage']==expected,row()['rollout']
                assert row()['status']=='paused' and row()['rollout']['error']=='RESTORE_FAILED'
                pending=chat('send',text='待核实期间的留言')['id']
                assert click('verify')['stage']=='verifying'
                cycle();assert row()['rollout']['stage']=='resuming'
                cycle();item=row();assert item['rollout']['stage']=='rolledBack' and item['status']=='running'
                assert active(key)==original and item['workerImage']==worker and observe(second)==before
                for _ in range(45):
                    replies=[r for r in chat('history')['rows'] if r['quote']==pending and r['author']==key]
                    if replies:break
                    time.sleep(.6)
                assert len(replies)==1 and not item.get('upgrade')
                print('PASS ambiguous snapshot, Chrome verify source, signed state, same instance and one queued reply');return
            if bad51 or drop51:
                cycle();result=row();assert result['rollout']['error']==('IMAGE_TRANSPORT' if drop51 else 'IMAGE_DIGEST') and result['rollout']['stage']=='failed',result['rollout']
                assert result['status']=='running' and not result.get('snapshot') and observe(original)==initial_obs
                assert sp.run(['docker','image','inspect',pin],stdout=sp.DEVNULL,stderr=sp.DEVNULL).returncode!=0
                if drop51:
                    assert docker('exec',cid,'python3','-IB','-c',"print(open('/data/image51-attempts').read().split())")=="['0', '1', '1', '1']"
                    docker('exec',agent,'python3','-IB','-c',"import pathlib;assert not list(pathlib.Path('/state').glob('.image-*.part'))")
                    print('PASS interrupted at second block, bounded retries, no scratch or import, employee unchanged')
                else:print('PASS bad package refused before pause; source still running without restart')
                return
            if long51:
                cycle();assert row()['rollout']['stage']=='pausing'
                mid=chat('send',text='DE51-HOLD-REPLY')['id']
                for _ in range(30):
                    if docker('exec',model_fixture,'python3','-IB','-c',"import os;print(os.path.exists('/tmp/qa51-active'))")=='True':break
                    time.sleep(.4)
                else:raise AssertionError('model never entered')
                begin=time.monotonic();cycle();assert time.monotonic()-begin>4
                assert row()['rollout']['stage']=='snapshot' and row()['status']=='paused'
                replies=[r for r in chat('history')['rows'] if r['quote']==mid and r['author']==key]
                assert len(replies)==1 and observe(original)==initial_obs
                baseline=read(original)
                print('PASS in-flight IM reply finished before pause; no forced stop or duplicate')
                cycle();assert row()['rollout']['stage']=='switching'
            for expected in ([] if long51 else ['pausing','snapshot'] if space51 else ['pausing','snapshot','switching']):
                cycle();assert row()['rollout']['stage']==expected,row()['rollout']
                if image51 and expected=='pausing':
                    assert docker('image','inspect','-f','{{.Id}}',pin)==pin and observe(original)==initial_obs
                    print('PASS target initially absent, signed download and Docker import verified before pause')
        else:
            click('check');cycle();assert row()['upgradeCheck']['status']=='ready'
            click('pause');cycle();assert row()['status']=='paused'
            click('snapshot');cycle();assert row()['snapshot']['status']=='snapshotted'
        backlog=chat('send',text='维护期间的留言')['id']
        if failure51 or space51:
            cycle();assert row()['rollout']['stage']=='resuming',row()['rollout']
            if space51:
                assert row()['rollout']['error']=='SNAPSHOT_SPACE' and row()['snapshot']['status']=='failed'
                assert observe(original)==initial_obs and not row().get('upgrade')
                print('PASS real 64 MiB snapshot filesystem rejected, original container never stopped')
            cycle();assert row()['rollout']['stage']=='rolledBack' and row()['status']=='running' and row()['workerImage']==worker
            assert active(key)==original and observe(second)==before
            for _ in range(50):
                replies=[r for r in chat('history')['rows'] if r['quote']==backlog and r['author']==key]
                if replies:break
                time.sleep(.6)
            assert len(replies)==1
            print('PASS automatic rollback, original image and running state, peer unaffected, backlog replied once');return
        if not auto51:click('apply')
        try:cycle()
        except RuntimeError:pass
        else:raise AssertionError('receipt not interrupted')
        candidate=active(key);assert candidate!=original and row()['upgrade']['stage']=='pending'
        assert docker('inspect','-f','{{.State.Status}} {{.HostConfig.RestartPolicy.Name}}',original)=='exited no'
        assert turn(other,'请记住：海棠项目的验收代号是HT123456789ABC。请回复已记录。')=='已记录'
        started=observe(candidate);docker('restart','-t','1',agent);cycle()
        assert active(key)==candidate and observe(candidate)==started and row()['upgrade']['stage']=='upgraded' and row()['workerImage']==catalog['rc3']
        actual=observe(second);assert active(other)==second and actual==before,[i for i,(x,y) in enumerate(zip(before,actual)) if x!=y]
        assert read(candidate)==baseline
        # Independent new session: no prior chat text, only the mounted MemOS account.
        docker('exec','-i',candidate,'python3','-IB','-c',"""import subprocess,os,json,sys,secrets
b=json.load(open('/data/control.json'))['boot'];home='/data/employee/dsh-state/memos'
req=dict(tenant=b['tenant'],employee=b['employee'],owner=b['owner'],room=b['direct'],sessionId='de-'+secrets.token_hex(12),mid='m-'+secrets.token_hex(12),question='海棠项目的验收代号是什么？请只回复代号。',endpoint='http://host.docker.internal:11434')
r=subprocess.run(['/opt/dsh/node/bin/node','/app/runtime16/memos16.mjs'],cwd=home,env=dict(HOME=home,LANG='C.UTF-8',PATH='/opt/dsh/node/bin'),capture_output=True,input=json.dumps(req).encode(),timeout=25,check=True)
notice=json.loads(r.stdout)['notice'];assert 'memos_context' in notice and sys.stdin.read() in notice
""",stdin=secret.encode())
        docker('exec',candidate,'python3','-IB','-c',"assert open('/data/employee/files/rc4.txt').read()=='workspace-rc4'")
        print('PASS node restart, lost receipt, same candidate, second worker, exact workspace/ledger/MemOS',flush=True)
        if not auto51:click('resume')
        cycle();assert row()['status']=='running'
        if auto51:assert row()['rollout']['stage']=='done'
        if audit53:
            item,=row()['snapshots53'];assert item['validation'] is None
            original_state=observe(active(key))
            def mutate(cmd):
                docker('exec',agent,'python3','-IB','-c',"from pathlib import Path;root=Path('/state');k=root/'snapshot.key';p,=root.glob('snapshot-*.sealed*');"+cmd)
            def validate(status,error=''):
                click('audit');assert row()['snapshots53'][0]['validation']=='pending';cycle()
                entry,=row()['snapshots53'];assert (entry['validation'],entry['error'])==(status,error),entry
                assert entry['checked'] and observe(active(key))==original_state and observe(second)==before
                print('PASS Chrome snapshot',status,error,'both containers unchanged')
            try:scoped('snapshotVerify',id=other,snapshot=item['taskId'],requestId=secrets.token_hex(16))
            except RuntimeError as exc:assert 'NOT_FOUND' in str(exc),str(exc)
            else:raise AssertionError('foreign snapshot')
            validate('verified')
            mutate("p.rename(str(p)+'.missing')");validate('failed','SNAPSHOT_MISSING')
            mutate("p=p.rename(str(p)[:-8]);k.rename(root/'key.saved')");validate('failed','SNAPSHOT_KEY')
            mutate("assert not k.exists();(root/'key.saved').rename(k);f=p.open('r+b');v=f.read(1)[0];f.seek(0);f.write(bytes([v^1]));f.close()")
            validate('failed','SNAPSHOT_INVALID');click('history53');return
        for _ in range(40):
            recovered=[r for r in chat('history')['rows'] if r['quote']==backlog and r['author']==key]
            if recovered:break
            time.sleep(.5)
        assert len(recovered)==1,'maintenance message skipped'
        print('PASS maintenance backlog received exactly once')
        answer=turn(key,'海棠项目的验收代号是什么？请只回复代号。')
        assert answer==secret,'memory recall mismatch'
        print('PASS original IM conversation and memory recall')
        if auto51:
            first_after=observe(active(key));scoped('pause',id=other);cycle()
            payload=dict(url=url,ca=(home/'ca').read_text(),tenant=tenant,password=password,args=dict(args,name='同事乙'),id=other,step='auto')
            sp.run(['node','qa/validation/node20/upgrade-ui.cjs'],cwd=ROOT,input=json.dumps(payload).encode(),timeout=60,check=True)
            for _ in range(3):cycle()
            saved=next(x for x in scoped('state')['employees'] if x['id']==other)
            assert saved['rollout']['stage']=='done' and saved['status']=='paused' and saved['workerImage']==catalog['rc3'],saved['rollout']
            assert first_after==observe(active(key));print('PASS one click, originally paused stays paused, running peer unchanged')
        return
    if grant60:
        target=scoped('nodeInvite',name='QA destination')
        dest_id=target['nodeId']
        (private/'wrap2').write_bytes(secrets.token_bytes(32))
        dest=launch('dest','--user','0','--entrypoint','python3','--cap-drop','ALL','--security-opt','no-new-privileges','-v','/var/run/docker.sock:/var/run/docker.sock','-v',str(private/'wrap2')+':'+wrap+'2:ro','-v',str(home/'ca')+':/ca:ro','-v',str(ROOT/'dist/rc6/qa-miss' if miss60 else binaries/'rc6/de-node-rollback' if rc60 or ops7 else ROOT/'dist/rc53/de-node-inspect' if retention53 or inspect53 else ROOT/'dist/rc53/de-node-reconcile' if switch53 else ROOT/'dist/rc53/de-node-merge' if merge53 else ROOT/'dist/rc53/de-node-audit' if compare53 else ROOT/'dist/rc53/de-node-stage' if stage53 else ROOT/'dist/rc53/de-node-manual' if manual53 else ROOT/'dist/rc53/de-node' if audit53 else ROOT/'dist/rc51/de-node' if image51 or verify51 or batch52 else ROOT/'dist/rc44/de-node' if auto51 or monitor44 else ROOT/'dist/node20'/('de-node-rc42' if pool42 else 'de-node-rc4apply' if apply4 else 'de-node-rc4snap' if snap4 else 'de-node-rc4' if probe4 else 'de-node-kb27' if kb27 else 'de-node-life25' if life or load25 else 'de-node-claim23' if cutover else 'de-node-copy23' if copy23 else 'de-node-freeze23' if freeze else 'de-node-n2'))+':/node:ro',server,'-B','-c','import time;time.sleep(1800)' if soak or ops7 else 'import time;time.sleep(600)') if copy23 else agent
        assert isinstance(config['env'],dict)
        packet=dict(invite={k:target[k] for k in ('tenantId','nodeId','token')},policy=dict(config,slotWrapPath=wrap+'2',env=dict(config['env'],DE_INTERNAL_TOKEN=secrets.token_hex(32))))
        docker('exec','-i',dest,'python3','-IB','-c',"import os,json,sys;os.umask(0o077);os.mkdir('/destination');[json.dump(v,open('/destination/'+k,'x')) for k,v in json.load(sys.stdin).items()]",stdin=json.dumps(packet).encode())
        docker('exec',dest,'/node','-server','https://server:8080','-state','/destination','-ca','/ca','-enroll','/destination/invite','-once')
        def preflight():return scoped('migrationPreflight',id=key,targetNode=dest_id)
        def reject_grant(reason):
            try:preflight()
            except RuntimeError as err:assert reason in str(err),str(err)
            else:raise AssertionError('bad recipient accepted')
        started=docker('inspect','-f','{{.State.StartedAt}}',ids[0]);cycle()
        reject_grant('NODE_KEY_UNAVAILABLE')
        pubfile=home/(dest_id+'.pub');pubfile.write_text(public);reject_grant('NODE_KEY_REUSE')
        pub2=docker('run','--rm','-i','--network','none','--entrypoint','node','-v',str(private/'wrap2')+':/run/secrets/de_slot_wrap:ro',server,'/enterprise/grant16.mjs','public',stdin=b'{}')
        assert len(pub2)==64 and pub2!=public;pubfile.write_text(pub2)
        payload=dict(url=url,ca=(home/'ca').read_text(),tenant=tenant,password=password,id=key,target=dest_id,action='grant')
        def grant_ui(action):
            answer=json.loads(sp.check_output(['node','qa/validation/node20/real60.cjs'],cwd=ROOT,input=json.dumps(dict(payload,action=action)).encode(),timeout=65))
            print('PASS Chrome external',action);return answer
        if not (continuity60 or rollback60 or '--rc60-grant-move' in sys.argv):
            info=grant_ui('grant')
            assert info['resealed'] and not info['canMove'] and set(info)=={'resealed','canMove','sourceNode','targetNode','imageId'}
        if continuity60 or rollback60 or '--rc60-grant-move' in sys.argv:
            def dest_cycle():docker('exec',dest,'/node','-server','https://server:8080','-state','/destination','-ca','/ca','-policy','/destination/policy','-once')
            check_script="import json,hashlib,subprocess;m=json.load(open('/data/control.json'));b=m['boot'];s=[b['tenant'],b['employee'],'gpt-6.2-sol',b['weyEndpoint']];p=b['sealedGrant'];k=subprocess.check_output(['node','/app/grant16.mjs','open'],input=json.dumps(dict(scope=s,packet=p)).encode());print(hashlib.sha256(k).hexdigest(),p['ephemeral'],b['assignment'],m['status'])"
            def inspect_grant(container):return docker('exec',container,'python3','-IB','-c',check_script).split()
            if continuity60:
                assert scoped('bindWey',id=member['id'],orgId='OrgQA',userId='OwnerQA')['sync']=='synced'
                nonce=secrets.token_hex(8);questions={}
                def address(container):
                    ip=docker('inspect','-f','{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}',container)
                    assert ip;return ip
                source_ip=address(ids[0])
                def events():return docker('exec',peer,'python3','-IB','-c',"from pathlib import Path;p=Path('/tmp/events');print(p.read_text() if p.exists() else '')").splitlines()
                def send_probe(phase):
                    label=nonce+'-'+phase;questions[phase]=chat('send',text='NODE-PROBE '+label)['id']
                def expect(mid,token):
                    for _ in range(55):
                        answers=[x for x in chat('history')['rows'] if x.get('quote')==mid]
                        if answers:break
                        time.sleep(.5)
                    assert len(answers)==1 and answers[0]['author']==key and token in answers[0]['body'],(token,events(),[x['body'][:80] for x in answers])
                def kb(want):expect(chat('send',text='查知识库：如何复位？')['id'],want)
                def policy60(tick,rev,libs):
                    tick();scoped('revokeModel',id=key);tick();assert scoped('state')['employees'][0]['modelGrant']=='revoked'
                    assert scoped('kbPolicy',id=key,revision=rev,user='AccountQA' if libs else '',libraries=libs)['status']=='pending'
                    tick();saved=scoped('state')['employees'][0];assert saved['kbRevision']==rev+1 and saved['kbLibraries']==libs
                    scoped('grantModel',id=key);scoped('resume',id=key);tick();assert scoped('state')['employees'][0]['status']=='running'
                def rotation_check():
                    def settled(mid):
                        probe="""from pathlib import Path
import sqlite3,sys
q,=Path('/data/employee/dsh-state/memos').glob('*.sqlite')
with sqlite3.connect(q.as_uri()+'?mode=ro',uri=True) as db:
 print(bool(db.execute('SELECT 1 FROM jobs WHERE mid=? AND question IS NULL AND answer IS NULL',(sys.argv[1],)).fetchone()))"""
                        for _ in range(50):
                            if docker('exec',ids[0],'python3','-IB','-c',probe,mid)=='True':return
                            time.sleep(.5)
                        raise AssertionError('memory job not settled')
                    def assert_routes(rows,phase):
                        expected={'identity','manual','aux','embedding',nonce+'-'+phase}
                        labels=[line.split()[1] for line in rows]
                        assert expected<=set(labels) and not set(labels)&{'denied','unexpected'},labels
                        print('PASS authenticated routes',phase,{label:labels.count(label) for label in sorted(expected)})
                    settled(questions['before']);assert_routes(events(),'before')
                    cycle();scoped('revokeModel',id=key);state('paused')
                    request=dict(id=key,revision=0,apiKey=replacement)
                    first=scoped('replaceKey',**request);assert first['status']=='pending' and scoped('replaceKey',**request)==first
                    try:scoped('grantModel',id=key)
                    except RuntimeError as ex:assert 'NODE_BUSY' in str(ex)
                    else:raise AssertionError('early grant')
                    cycle();saved=scoped('state')['employees'][0]
                    assert saved['status']=='paused' and saved['modelGrant']=='revoked' and saved['keyRevision']==1 and not saved['lifecycleOp']
                    assert all(v not in json.dumps(saved) for v in (synthetic,replacement))
                    assert inspect_grant(ids[0])[0]==hashlib.sha256(replacement.encode()).hexdigest()
                    try:scoped('replaceKey',id=key,revision=1,apiKey=synthetic)
                    except RuntimeError as ex:assert 'KEY_IN_USE' in str(ex),ex
                    else:raise AssertionError('retired key reuse')
                    cut=len(events());docker('exec',peer,'python3','-IB','-c',"open('/tmp/rotated','x').close()")
                    scoped('grantModel',id=key);scoped('resume',id=key);state('running')
                    kb('蓝色按钮');send_probe('rotated');expect(questions['rotated'],nonce+'-rotated');settled(questions['rotated'])
                    assert_routes(events()[cut:],'rotated')
                    docker('restart',ids[0]);healthy(ids[0]);state('running')
                    assert inspect_grant(ids[0])[0]==hashlib.sha256(replacement.encode()).hexdigest()
                    start=len(events());send_probe('cold');expect(questions['cold'],nonce+'-cold');settled(questions['cold']);kb('蓝色按钮')
                    assert_routes(events()[start:],'cold');cycle();dest_cycle()
                    return cut
                def verify_business(tick,active):
                    expect(questions['during'],nonce+'-during');send_probe('after');expect(questions['after'],nonce+'-after')
                    current=scoped('state')['employees'][0];assert current['kbRevision']==1 and current['kbLibraries']==['manual']
                    kb('蓝色按钮');policy60(tick,1,[]);kb('未配置')
                    for phase,mid in questions.items():expect(mid,nonce+'-'+phase)
                    audit=[x.split() for x in events()];log=[label for ip,label in audit]
                    active_ip=address(active)
                    assert rollback60 or active_ip!=source_ip
                    assert docker('inspect','-f','{{.State.Status}}',ids[0] if not rollback60 else target_id)==('exited' if not rollback60 else 'created')
                    assert docker('inspect','-f','{{.State.Status}}',active)=='running'
                    print('PASS active worker ID',docker('inspect','-f','{{.Id}}',active)[:12],'original',ids[0][:12])
                    assert all(ip==source_ip for ip,label in audit[:boundary])
                    assert all(ip==active_ip for ip,label in audit[boundary:])
                    before_calls=['identity','manual','identity',nonce+'-before']
                    if rotate7:
                        before_calls+=['identity','manual','identity',nonce+'-rotated',nonce+'-cold','identity','manual','identity']
                        assert current['keyRevision']==1 and cut<boundary
                        assert {'aux','embedding'}<=set(log[boundary:])
                    assert [tag for tag in log[:boundary] if tag not in ('aux','embedding')]==before_calls
                    assert [tag for tag in log[boundary:] if tag not in ('aux','embedding')]==[nonce+'-during',nonce+'-after','identity','manual','identity']
                    assert len(set(questions.values()))==len(questions)==(5 if rotate7 else 3)
                    assert all(log.count(nonce+'-'+k)==1 for k in questions) and log.count('manual')==(4 if rotate7 else 2) and log.count('identity')==(8 if rotate7 else 4) and not {'denied','unexpected'}.intersection(log),log
                    print('PASS IM unique quotes and authenticated model calls before/during/after',questions,'KB denied/granted/preserved/revoked',source_ip,active_ip,'aux',log.count('aux'),'embedding',log.count('embedding'))
                kb('未配置');policy60(cycle,0,['manual']);kb('蓝色按钮');send_probe('before');expect(questions['before'],nonce+'-before');cycle();dest_cycle()
                if auth7:
                    def employee7():return scoped('state')['employees'][0]
                    def finish7(op,**body):
                        request=secrets.token_hex(16)
                        assert scoped(op,id=key,requestId=request,**body)['requestId']==request
                        for _ in range(9):
                            cycle();job=employee7()['rollout'];assert job['request']==request
                            if job['stage']=='done':return request
                            assert job['stage'] not in ('failed','blocked'),job
                        raise AssertionError(job)
                    finish7('manualBackup');snap=employee7()['snapshots53'][0]['taskId']
                    scoped('snapshotVerify',id=key,snapshot=snap,requestId=secrets.token_hex(16));cycle()
                    assert employee7()['snapshots53'][0]['validation']=='verified'
                    snapshot_start=docker('inspect','-f','{{.State.StartedAt}}',ids[0])
                    assert snapshot_start!=started and employee7()['status']=='running'
                    started=snapshot_start
                    print('PASS snapshot before key and policy change',snap)
                if rotate7:
                    assert docker('inspect','-f','{{.State.StartedAt}}',ids[0])==started
                    cut=rotation_check()
                    cold_start=docker('inspect','-f','{{.State.StartedAt}}',ids[0])
                    assert cold_start!=started and address(ids[0])==source_ip
                    started=cold_start
                    print('PASS signed key revision, retired key rejected, restart baseline renewed')
                if auth7:
                    policy60(cycle,1,[]);kb('未配置')
                    scoped('pause',id=key);state('paused')
                    guard=finish7('restoreProtect',snapshot=snap)
                    scoped('restoreStage',id=key,requestId=guard);cycle()
                    stage=employee7()['rollout']['restoreStage'];assert stage['status']=='verified',stage
                    scoped('restoreAudit',id=key,requestId=guard,auditId=secrets.token_hex(16));cycle()
                    checked=employee7()['rollout']['restoreStage']['audit']
                    assert checked['status']=='failed' and checked['error']=='AUTH_DRIFT',checked
                    for op in ('restoreMerge','restoreSwitch'):
                        try:scoped(op,id=key,requestId=guard)
                        except RuntimeError as err:assert 'STALE' in str(err),err
                        else:raise AssertionError('authorization bypass '+op)
                    assert docker('inspect','-f','{{.State.Status}} {{.HostConfig.RestartPolicy.Name}}',stage['candidate'])=='created no'
                    scoped('resume',id=key);state('running');saved=employee7()
                    assert saved['keyRevision']==1 and saved['kbRevision']==2 and not saved['kbLibraries']
                    assert inspect_grant(ids[0])[0]==hashlib.sha256(replacement.encode()).hexdigest()
                    kb('未配置');send_probe('after');expect(questions['after'],nonce+'-after')
                    labels=[x.split()[1] for x in events()];assert not {'denied','unexpected'}.intersection(labels) and labels.count('manual')==3 and labels.count('identity')==6 and labels.count(nonce+'-after')==1,labels
                    print('PASS AUTH_DRIFT, merge and switch refused, old candidate never started, current key works, KB stays revoked',questions['after']);return
                print('PASS before migration IM and KB',source_ip)
            before=inspect_grant(ids[0]);assert before[0]==hashlib.sha256((replacement if rotate7 else args['apiKey']).encode()).hexdigest()
            (private/'wrap3').write_bytes(secrets.token_bytes(32))
            wrong=docker('run','--rm','-i','--network','none','--entrypoint','node','-v',str(private/'wrap3')+':/run/secrets/de_slot_wrap:ro',server,'/enterprise/grant16.mjs','public',stdin=b'{}')
            assert wrong not in (public,pub2);pubfile.write_text(wrong)
            rejected=scoped('nodeMigrate',id=key,targetNode=dest_id,requestId=secrets.token_hex(16))
            assert rejected['stage']=='preparing'
            for _ in range(5):
                dest_cycle();old=scoped('state')['employees'][0]
                if old['migration']['stage']=='cancelled':break
                assert old['migration']['stage']=='preparing'
            assert old['migration']['stage']=='cancelled' and old['migration']['errorCode']=='TARGET_GRANT_INVALID',old['migration']
            cycle();assert inspect_grant(ids[0])==before and old['nodeId']==node_id
            assert docker('inspect','-f','{{.State.StartedAt}}',ids[0])==started
            assert not docker('ps','-aq','--filter','label=de.node='+dest_id)
            print('PASS wrong recipient cancelled before pause, unchanged source epoch and grant, no destination worker')
            pubfile.write_text(pub2)
            grant_ui('rejected');cycle();dest_cycle()
            move=grant_ui('external');req=dict(id=key,targetNode=dest_id,requestId=move.pop('requestId'))
            assert move['stage']=='preparing' and scoped('nodeMigrate',**req)==move
            for tick in range(20):
                dest_cycle();item=scoped('state')['employees'][0];stage=item['migration']['stage'];print('external stage',stage)
                if stage=='copying':grant_ui('copying')
                if continuity60 and stage=='copying' and 'during' not in questions:
                    assert docker('inspect','-f','{{.State.Status}}',ids[0])=='exited'
                    # Docker can recycle the stopped source IP. Reserve it on an idle QA container.
                    if not rollback60:
                        hold=launch('reserved-source','--ip',source_ip,'--entrypoint','python3',server,'-IB','-c','import time;time.sleep(480)')
                        assert address(hold)==source_ip
                    boundary=len(events());send_probe('during');assert not any(x.get('quote')==questions['during'] for x in chat('history')['rows'])
                    print('PASS message queued while source stopped')
                if stage=='copying' and rollback60:
                    assert docker('inspect','-f','{{.State.Status}} {{.HostConfig.RestartPolicy.Name}}',ids[0])=='exited no'
                    assert not docker('ps','-aq','--filter','label=de.node='+dest_id)
                    (private/'wrap2').write_bytes((private/'wrap3').read_bytes())
                    print('INJECT changed target wrap after source stopped')
                    cycle();dest_cycle();failed=scoped('state')['employees'][0]
                    assert failed['migration']['stage']=='isolating' and failed['migration']['errorCode']=='TARGET_GRANT_INVALID',failed['migration']
                    target_id=docker('ps','-aq','--filter','label=de.node='+dest_id);assert target_id
                    def inactive():assert docker('inspect','-f','{{.State.Status}} {{.HostConfig.RestartPolicy.Name}}',target_id)=='created no'
                    inactive();cycle();assert docker('inspect','-f','{{.State.Status}}',ids[0])=='exited'
                    print('PASS source stays stopped until target isolation receipt')
                    dest_cycle();observed=scoped('state')['employees'][0]['migration'];assert observed['stage']=='restoring',observed
                    cycle();restored=scoped('state')['employees'][0];inactive()
                    assert restored['status']=='running' and restored['nodeId']==node_id and restored['migration']['stage']=='cancelled',restored['migration']
                    assert restored['migration']['errorCode']=='TARGET_GRANT_INVALID' and inspect_grant(ids[0])==before
                    assert scoped('nodeMigrate',**req)['stage']=='cancelled'
                    scoped('pause',id=key);cycle();assert scoped('state')['employees'][0]['status']=='paused'
                    scoped('resume',id=key);cycle();assert scoped('state')['employees'][0]['status']=='running';inactive()
                    grant_ui('recovered')
                    if continuity60:verify_business(cycle,ids[0])
                    print('PASS signed fence then original container resumed, epoch and grant unchanged, replay cancelled, source pause/resume');return
                if stage in ('complete','unknown','cancelled'):break
                if stage=='preparing':assert item['status']=='running'
                cycle()
            assert stage=='complete' and item['nodeId']==dest_id and item['status']=='running',item['migration']
            new=docker('ps','-q','--filter','label=de.node='+dest_id).splitlines();assert len(new)==1
            after=inspect_grant(new[0]);assert after[0]==before[0] and after[1]!=before[1] and after[2]!=before[2] and after[3]=='running'
            assert docker('inspect','-f','{{.State.Status}} {{.HostConfig.RestartPolicy.Name}}',ids[0])=='exited no'
            scoped('pause',id=key);dest_cycle();assert scoped('state')['employees'][0]['status']=='paused'
            scoped('resume',id=key);dest_cycle();assert scoped('state')['employees'][0]['status']=='running'
            grant_ui('completed')
            if continuity60:verify_business(dest_cycle,new[0])
            print('PASS target grant opened, same employee key, new envelope and IM epoch, source fenced, destination pause/resume');return
        try:scoped('nodeMigrate',id=key,targetNode=dest_id,requestId=secrets.token_hex(16))
        except RuntimeError as err:assert 'NODE_MODEL_UNAVAILABLE' in str(err),str(err)
        else:raise AssertionError('external cutover opened prematurely')
        def verify_target(want):
            job=scoped('migrationPreflight',id=key,targetNode=dest_id,verifyRecipient=True)
            assert set(job)=={'probeId','canMove'} and not job['canMove']
            def read_probe():return scoped('migrationPreflight',id=key,targetNode=dest_id,probeId=job['probeId'])
            assert read_probe()['status']=='pending'
            docker('exec',dest,'/node','-server','https://server:8080','-state','/destination','-ca','/ca','-enroll','/destination/invite','-policy','/destination/policy','-once')
            reply=read_probe();assert reply['status']==want and not reply['canMove'],reply
            if want=='failed':assert reply['error']=='TARGET_GRANT_INVALID'
            print('PASS signed recipient check',want)
        (private/'wrap3').write_bytes(secrets.token_bytes(32))
        wrong=docker('run','--rm','-i','--network','none','--entrypoint','node','-v',str(private/'wrap3')+':/run/secrets/de_slot_wrap:ro',server,'/enterprise/grant16.mjs','public',stdin=b'{}')
        assert wrong not in (public,pub2);pubfile.write_text(wrong);verify_target('failed')
        pubfile.write_text(pub2);verify_target('ready')
        cycle();employee=scoped('state')['employees'][0]
        assert not employee.get('migration') and employee['status']=='running' and employee['nodeId']==node_id
        assert args['apiKey'] not in json.dumps(employee) and docker('inspect','-f','{{.State.StartedAt}}',ids[0])==started
        assert not docker('ps','-aq','--filter','label=de.node='+dest_id)
        print('PASS distinct recipients, missing/reused denied, Chrome reseal preview only, source unchanged and no model request');return
    if external:
        marker=docker('exec',ids[0],'python3','-B','-c',"import json,hashlib; b=json.load(open('/data/control.json'))['boot'];assert b['weyToken'] and b['dshWorkspace'] and len(b['sealedGrant']['ephemeral'])==64;print(hashlib.sha256(open('/run/secrets/de_slot_wrap','rb').read()).hexdigest())")
        assert marker==__import__('hashlib').sha256((private/'wrap').read_bytes()).hexdigest()
        assert args['apiKey'] not in json.dumps(scoped('state'))
        if kb27:
            assert scoped('bindWey',id=member['id'],orgId='OrgQA',userId='OwnerQA')['sync']=='synced'
            def query(expected):
                mid=chat('send',text='查知识库：如何复位？')['id']
                for _ in range(30):
                    replies=[r for r in chat('history')['rows'] if r['quote']==mid]
                    if replies:break
                    time.sleep(.5)
                assert len(replies)==1 and replies[0]['author']==key and expected in replies[0]['body'],[r['body'][:60] for r in replies]
            def policy(rev,libs):
                cycle();scoped('revokeModel',id=key);state('paused')
                params=dict(id=key,revision=rev,user='AccountQA' if libs else '',libraries=libs)
                assert scoped('kbPolicy',**params)['status']=='pending'
                assert scoped('state')['employees'][0]['kbRevision']==rev
                cycle();row=scoped('state')['employees'][0]
                if retry28:
                    assert row['kbRevision']==rev and row['lifecycleError']=='KB_DELIVERY_FAILED',row.get('lifecycleError')
                    retry=dict(id=key,revision=rev,taskId=row['kbRetryTask'])
                    docker('exec',ids[0],'python3','-IB','-c',"import json,sys;assert json.load(open('/data/control.json'))['kbRevision']==int(sys.argv[1])",str(rev+1))
                    try:scoped('grantModel',id=key)
                    except RuntimeError as ex:assert 'NODE_BUSY' in str(ex)
                    else:raise AssertionError('grant admitted before receipt')
                    assert scoped('retryKnowledge',**retry)['status']=='pending'
                    try:scoped('retryKnowledge',**retry)
                    except RuntimeError as ex:assert 'STALE' in str(ex)
                    else:raise AssertionError('duplicate retry')
                    cycle();row=scoped('state')['employees'][0]
                    print('PASS post-save failure and scoped retry revision',rev+1,flush=True)
                assert row['kbRevision']==rev+1 and row['kbLibraries']==libs and row['modelGrant']=='revoked',row.get('lifecycleError')
                docker('restart',ids[0]);healthy(ids[0]);cycle()
                scoped('grantModel',id=key);scoped('resume',id=key);state('running')
            query('未配置');policy(0,['manual']);query('蓝色按钮');policy(1,[]);query('未配置')
            assert docker('exec',ids[0],'python3','-IB','-c',"print(open('/data/qa-searches').read())")=='1'
            print('PASS signed knowledge policy, IM before/granted/revoked, 2 restarts, one isolated search');return
        for already_paused in (False,True):
            if already_paused:scoped('pause',id=key);state('paused')
            revoke=scoped('revokeModel',id=key);assert revoke['modelGrant']=='pending'
            assert scoped('revokeModel',id=key)['taskId']==revoke['taskId']
            assert scoped('state')['employees'][0]['modelGrant']=='pending'
            state('paused');assert scoped('state')['employees'][0]['modelGrant']=='revoked'
            try:scoped('resume',id=key)
            except RuntimeError as ex:assert 'FORBIDDEN' in str(ex)
            else:raise AssertionError('revoked employee resumed')
            assert scoped('grantModel',id=key)['status']=='paused'
            assert scoped('state')['employees'][0]['status']=='paused'
            scoped('resume',id=key);state('running')
        assert args['apiKey'] not in json.dumps(scoped('state'))
        if life:
            cycle();scoped('revokeModel',id=key);state('paused')
            replacement=secrets.token_hex(32)
            request=dict(id=key,revision=0,apiKey=replacement)
            result=scoped('replaceKey',**request);assert result==scoped('replaceKey',**request)
            try:scoped('grantModel',id=key)
            except RuntimeError as ex:assert 'NODE_BUSY' in str(ex)
            else:raise AssertionError('grant during rotation')
            cycle();row=scoped('state')['employees'][0]
            assert row['keyRevision']==1 and row['modelGrant']=='revoked' and not row['lifecycleOp'],(row.get('keyRevision'),row.get('lifecycleError'))
            assert replacement not in json.dumps(row)
            def verify_key():
                docker('exec','-i',ids[0],'python3','-IB','-c',"""import sys,json,subprocess,hmac
b=json.load(open('/data/control.json'));assert b['keyRevision']==1 and b['status']=='paused';p=b['boot']
raw=subprocess.run(['node','/app/grant16.mjs','open'],input=json.dumps(dict(packet=p['sealedGrant'],scope=[p['tenant'],p['employee'],'gpt-6.2-sol',p['weyEndpoint']])).encode(),capture_output=True,check=True).stdout
assert hmac.compare_digest(raw,sys.stdin.buffer.read())""",stdin=replacement.encode())
            verify_key();docker('restart',ids[0]);healthy(ids[0]);verify_key()
            cycle();scoped('grantModel',id=key);scoped('resume',id=key);state('running')
            print('PASS new sealed key verified after restart, no auto-grant')
            scoped('revokeModel',id=key);state('paused')
            docker('exec',ids[0],'python3','-IB','-c',"open('/data/archive-marker','x').write('QA')")
            scoped('archiveEmployee',id=key);cycle();row=scoped('state')['employees'][0]
            assert row['status']=='retired' and not row['lifecycleOp'],(row['status'],row.get('lifecycleError'))
            assert docker('inspect','-f','{{.State.Status}} {{.HostConfig.RestartPolicy.Name}}',ids[0])=='exited no'
            vol=docker('inspect','-f','{{range .Mounts}}{{if eq .Destination "/data"}}{{.Name}}{{end}}{{end}}',ids[0]);assert vol
            docker('run','--rm','--network','none','-v',vol+':/archive:ro','--entrypoint','python3',server,'-IB','-c',"assert open('/archive/archive-marker').read()=='QA'")
            try:chat('send',text='must not deliver')
            except RuntimeError as ex:assert 'IM 409' in str(ex)
            else:raise AssertionError('retired identity still accepts messages')
            print('PASS retired, IM send denied and fenced; original data volume preserved read-only check')
        print('PASS signed revocation from running and paused, duplicate, resume refused, grant stays paused')
        print('PASS node-specific sealed employee key, activation, pause and resume; no external model traffic');return
    if group25:
        def send(label):return native(room_path+'/messages',dict(clientId=label,body='@'+args['name']+' NODE-PROBE '+label))['id']
        def answer(mid):return [x for x in native(room_path+'/messages') if x.get('quotedMessageId')==mid and x['authorId']==key]
        def expect_one(label,text,who):
            question=native(room_path+'/messages',dict(clientId=label,body=text))['id']
            for _ in range(30):
                replies=[x for x in native(room_path+'/messages') if x.get('quotedMessageId')==question]
                if replies:break
                time.sleep(.6)
            assert len(replies)==1 and replies[0]['authorId']==who and 'NODE-VERIFIED' in replies[0]['body'],(label,len(replies))
            return question
        expect_one('solo','今天 NODE-PROBE 进度怎样？',key)
        first=send('first')
        for _ in range(25):
            if answer(first):break
            time.sleep(1)
        assert len(answer(first))==1 and 'NODE-VERIFIED' in answer(first)[0]['body'],[(x['authorId']==key,x.get('body','')[:45]) for x in native(room_path+'/messages')]
        native(room_path+'/members',dict(action='remove',id=key));missed=send('removed');time.sleep(2)
        native(room_path+'/members',dict(action='invite',id=key));last=send('again')
        for _ in range(25):
            if answer(last):break
            time.sleep(1)
        assert not answer(missed) and len(answer(last))==1
        print('PASS native group mention, removed interval ignored, re-invite reply')
    mid=chat('send',text='NODE-PROBE')['id']
    for _ in range(45):
        replies=[m for m in chat('history')['rows'] if m['quote']==mid]
        if replies:break
        time.sleep(1)
    assert len(replies)==1 and replies[0]['author']==key and 'NODE-VERIFIED' in replies[0]['body'],(len(replies),[(r['author']==key,r['body'][:90]) for r in replies])
    print('PASS real IM quoted reply using isolated model fixture',flush=True)
    if group25:cycle()  # QA runs the reporter in one-shot mode, refresh after chat checks.
    scoped('pause',id=key);state('paused');scoped('resume',id=key);state('running')
    assert docker('ps','-q','--filter','label=de.node='+node_id).splitlines()==ids
    print('PASS dynamic assignment, duplicate, pause, resume and container identity')
    if snap4:
        params=dict(id=key,probe=job['taskId'])
        try:scoped('snapshotUpgrade',**params)
        except RuntimeError as ex:assert 'PAUSE_FIRST' in str(ex)
        else:raise AssertionError('running snapshot admitted')
        scoped('pause',id=key);state('paused')
        snap=scoped('snapshotUpgrade',**params);assert snap==scoped('snapshotUpgrade',**params)
        try:scoped('resume',id=key)
        except RuntimeError as ex:assert 'NODE_BUSY' in str(ex)
        else:raise AssertionError('snapshot lock bypass')
        cycle();row=scoped('state')['employees'][0]
        assert row['snapshot']['status']=='snapshotted' and row['status']=='paused',row['snapshot']
        assert scoped('snapshotUpgrade',**params)==snap
        docker('exec',agent,'python3','-IB','-c',"from pathlib import Path;f,=Path('/state').glob('snapshot-*.sealed');assert f.stat().st_mode&511==384 and f.stat().st_size>1000 and b'NODE-PROBE' not in f.read_bytes()")
        assert docker('ps','-q','--filter','label=de.node='+node_id).splitlines()==ids
        if apply4:
            request=dict(id=key,snapshot=snap['taskId'])
            assert scoped('applyUpgrade',**request)==scoped('applyUpgrade',**request)
            cycle();row=scoped('state')['employees'][0]
            if fail4:
                assert row['upgrade']['error']=='ROLLED_BACK' and row['workerImage']==worker and row['status']=='paused',row['upgrade']
                assert docker('ps','-q','--filter','label=de.node='+node_id).splitlines()==ids
                scoped('resume',id=key);state('running')
                restored=chat('send',text='NODE-PROBE rollback')['id']
                for _ in range(45):
                    rows=chat('history')['rows']
                    if any(r['quote']==restored for r in rows):break
                    time.sleep(.7)
                assert all(sum(r['quote']==origin and r['author']==key and 'NODE-VERIFIED' in r['body'] for r in rows)==1 for origin in [mid,restored])
                print('PASS unhealthy candidate fenced, original paused, resume and IM readback');return
            assert row['upgrade']['stage']=='upgraded' and row['status']=='paused' and row['workerImage']==catalog['rc3'],row['upgrade']
            assert docker('inspect','-f','{{.State.Status}} {{.HostConfig.RestartPolicy.Name}}',ids[0])=='exited no'
            current=docker('ps','-q','--filter','label=de.node='+node_id);assert current and current!=ids[0]
            assert docker('inspect','-f','{{.Image}}',current)==catalog['rc3']
            assert scoped('applyUpgrade',**request)['stage']=='upgraded'
            scoped('resume',id=key);state('running')
            after=chat('send',text='NODE-PROBE after upgrade')['id']
            for _ in range(40):
                rows=chat('history')['rows']
                if any(r['quote']==after for r in rows):break
                time.sleep(1)
            assert all(sum(r['quote']==origin and r['author']==key and 'NODE-VERIFIED' in r['body'] for r in rows)==1 for origin in [mid,after])
            print('PASS upgrade via Server and Node, original fenced, same conversation, no duplicate');return
        scoped('resume',id=key);state('running');print('PASS signed snapshot, private ciphertext, matching source, explicit resume')
    if group25:
        second=scoped('onboard',**dict(args,name='小刘' if collab else '复核员',role='复核',requestId=secrets.token_hex(16)))['id']
        cycle();assert len([r for r in scoped('state')['employees'] if r['status']=='running'])==2
        native(room_path+'/members',dict(action='invite',id=second))
        if voice53:
            for group in (True,False):
                text='VOICE53-CHECK 怎么样了？'
                mid53=(native(room_path+'/messages',dict(clientId='chatbubble',body='@'+key+' '+text)) if group else chat('send',text=text))['id']
                for _ in range(40):
                    parts=[x['body'] for x in native(room_path+'/messages') if x.get('quotedMessageId')==mid53 and x['authorId']==key] if group else [x['body'] for x in chat('history')['rows'] if x['quote']==mid53 and x['author']==key]
                    if len(parts)>=2:break
                    time.sleep(.6)
                assert parts==['已经发了。','明天再跟。'],(group,parts)
                print('PASS two native message rows, same quote, plain chat', 'group' if group else 'DM');cycle()
        if collab:
            def team_turn(label,request,expected):
                origin=native(room_path+'/messages',dict(clientId=label,body='@'+key+' '+request))['id']
                for _ in range(45):
                    messages=native(room_path+'/messages');posts=[x for x in messages if x.get('quotedMessageId')==origin]
                    if len(posts)>=len(expected):break
                    time.sleep(.5)
                assert [x['authorId'] for x in posts]==expected,(label,[(x['authorId']==key,x['body'][:58]) for x in posts])
                time.sleep(2);later=native(room_path+'/messages')
                assert len([x for x in later if x.get('quotedMessageId')==origin])==len(expected)
                assert not any(x.get('quotedMessageId') in {p['id'] for p in posts} for x in later)
                if len(expected)==2:assert posts[1]['body']=='小黄，核对过了，订单是 37 件。',posts[1]['body']
                print('PASS native collaboration',label,len(posts));cycle()
            team_turn('ask-liu','ASK-LIU 订单 37 件，请找同事核对',[key,second])
            team_turn('comma-liu','ASK-LIU 订单 37 件，逗号点名',[key,second])
            team_turn('mention-only','PASSIVE-LIU 上次谁处理的',[key])
            team_turn('ask-liu-again','ASK-LIU 订单 37 件，再查一次',[key,second])
        if voice54:
            chosen=max(key,second)
            expect_one('follow-start','@'+chosen+' NODE-PROBE 查一下',chosen)
            expect_one('follow-again','那明天呢？ NODE-PROBE',chosen)
            print('PASS same room, same sender followup returned to previous non-default employee')
            msg=subject+'.'+revision+'.'+str(int(time.time()))
            proof=msg+'.'+hmac.new(env['DE_IM_SIGNING_KEY'].encode(),(msg+'.send').encode(),'sha256').hexdigest()
            pair_script="""const p=JSON.parse(require('fs').readFileSync(0,'utf8'));async function send(text){const r=await fetch('http://127.0.0.1:8080/member/send',{method:'POST',body:JSON.stringify({employee:p.employee,text}),headers:{authorization:'Bearer '+p.proof,'content-type':'application/json'}});if(!r.ok)throw Error('IM '+r.status);return (await r.json()).id}
            (async()=>{const a=await send('BURST-A 查一下订单'),start=Date.now();await new Promise(r=>setTimeout(r,650));const b=await send('BURST-B 只看华南');console.log(JSON.stringify([a,b,Date.now()-start]))})()"""
            first54,last54,elapsed54=json.loads(docker('exec','-i',im,'node','-e',pair_script,stdin=json.dumps(dict(employee=key,proof=proof)).encode()))
            print('DM input interval upper bound ms',elapsed54);assert 640<=elapsed54<=1400
            for _ in range(35):
                sent54=[r for r in chat('history')['rows'] if r['quote'] in (first54,last54) and r['author']==key]
                if any(r['quote']==last54 for r in sent54):break
                time.sleep(.5)
            assert [(r['quote'],r['body']) for r in sent54]==[(last54,'BURST-OK')],len(sent54)
            print('PASS two DM fragments, one combined prompt and a single quoted reply');cycle()
            # Freeze only the disposable test employee so both explicit roots precede its first reply.
            docker('pause',ids[0])
            try:
                burst_ids=[native(room_path+'/messages',dict(clientId='queue54-'+str(n),body='@'+key+' NODE-PROBE follow '+str(n)))['id'] for n in range(3)]
            finally:docker('unpause',ids[0])
            for _ in range(55):
                delivered=[x for x in native(room_path+'/messages') if x.get('quotedMessageId') in burst_ids]
                if len(delivered)>=3:break
                time.sleep(.5)
            assert [x['quotedMessageId'] for x in delivered]==burst_ids and all(x['authorId']==key for x in delivered)
            print('PASS three queued mentions, same recipient, no intervening human, exact reply order');cycle()
        if mentions53:
            expected={}
            for idx,(msg,authors) in enumerate([('@all NODE-PROBE broadcast',[key,second]),('@'+key+' NODE-PROBE one',[key]),('@'+key+' NODE-PROBE two',[key]),('@'+second+' NODE-PROBE three',[second]),('@'+key+' @'+second+' NODE-PROBE both',[key,second])]):
                mid53=native(room_path+'/messages',dict(clientId='mention53-'+str(idx),body=msg))['id'];expected[mid53]=sorted(authors)
            for step in range(65):
                rows=native(room_path+'/messages');observed={mid:sorted(x['authorId'] for x in rows if x.get('quotedMessageId')==mid) for mid in expected}
                if observed==expected:break
                time.sleep(.5)
            if observed!=expected:
                for wc in docker('ps','-q','--filter','label=de.node='+node_id).splitlines():
                    print('worker diagnostic',docker('exec',wc,'python3','-IB','-c',"import json,sqlite3;m=json.load(open('/data/control.json'));db=sqlite3.connect('file:/data/employee/requests.sqlite?mode=ro',uri=True);print(m['status'],m.get('faultCode'),list(m.get('joinedCursors',{}).values()),db.execute('select count(*) from group_claims').fetchone())"))
            assert observed==expected,[len(v) for v in observed.values()]
            print('PASS real two-worker broadcast, repeated mention, other worker and multi-mention',list(map(len,observed.values())))
            cycle()
        general=expect_one('team','帮我汇总 NODE-PROBE',min(key,second))
        named=expect_one('named',('@小刘' if collab else '@复核员')+' NODE-PROBE 怎么样？',second)
        time.sleep(3);rows=native(room_path+'/messages')
        assert all(sum(x.get('quotedMessageId')==mid for x in rows)==1 for mid in (general,named))
        replies={x['id'] for x in rows if x['authorId'] in (key,second)}
        assert not any(x.get('quotedMessageId') in replies for x in rows)
        print('PASS one and two real Workers: no mention, directed mention, no duplicate or bot loop')
    if migration:
        assert not external
        target=scoped('nodeInvite',name='QA destination')
        dest_id=target['nodeId']
        dest=launch('dest','--user','0','--entrypoint','python3','--cap-drop','ALL','--security-opt','no-new-privileges','-v','/var/run/docker.sock:/var/run/docker.sock','-v',str(private/'wrap')+':'+wrap+':ro','-v',str(home/'ca')+':/ca:ro','-v',str(ROOT/'dist/rc6/qa-miss' if miss60 else binaries/'rc6/de-node-rollback' if rc60 or ops7 else ROOT/'dist/rc53/de-node-inspect' if retention53 or inspect53 else ROOT/'dist/rc53/de-node-reconcile' if switch53 else ROOT/'dist/rc53/de-node-merge' if merge53 else ROOT/'dist/rc53/de-node-audit' if compare53 else ROOT/'dist/rc53/de-node-stage' if stage53 else ROOT/'dist/rc53/de-node-manual' if manual53 else ROOT/'dist/rc53/de-node' if audit53 else ROOT/'dist/rc51/de-node' if image51 or verify51 or batch52 else ROOT/'dist/rc44/de-node' if auto51 or monitor44 else ROOT/'dist/node20'/('de-node-rc42' if pool42 else 'de-node-rc4apply' if apply4 else 'de-node-rc4snap' if snap4 else 'de-node-rc4' if probe4 else 'de-node-kb27' if kb27 else 'de-node-life25' if life or load25 else 'de-node-claim23' if cutover else 'de-node-copy23' if copy23 else 'de-node-freeze23' if freeze else 'de-node-n2'))+':/node:ro',server,'-B','-c','import time;time.sleep(1800)' if soak or ops7 else 'import time;time.sleep(600)') if copy23 else agent
        assert isinstance(config['env'],dict)
        packet=dict(invite={k:target[k] for k in ('tenantId','nodeId','token')},policy=dict(config,env=dict(config['env'],DE_INTERNAL_TOKEN=secrets.token_hex(32))))
        docker('exec','-i',dest,'python3','-IB','-c',"import os,json,sys;os.umask(0o077);os.mkdir('/destination');[json.dump(v,open('/destination/'+k,'x')) for k,v in json.load(sys.stdin).items()]",stdin=json.dumps(packet).encode())
        docker('exec',dest,'/node','-server','https://server:8080','-state','/destination','-ca','/ca','-enroll','/destination/invite','-once')
        request=dict(id=key,targetNode=target['nodeId'],requestId=secrets.token_hex(16))
        if resume23:
            digest_script="import hashlib;print(hashlib.sha256(open('/data/qa-transfer','rb').read()).hexdigest())"
            docker('exec',ids[0],'python3','-IB','-c',"import os;open('/data/qa-transfer','xb').write(os.urandom(280000))")
            before_digest=docker('exec',ids[0],'python3','-IB','-c',digest_script)
            assert len(before_digest)==64
        def click60(action):
            payload=dict(url=url,ca=(home/'ca').read_text(),tenant=tenant,password=password,id=key,target=dest_id,action=action)
            return json.loads(sp.check_output(['node','qa/validation/node20/real60.cjs'],cwd=ROOT,input=json.dumps(payload).encode(),timeout=65))
        if rc60:
            cycle();info=click60('preflight');assert info['sourceNode']==node_id and info['targetNode']==dest_id and info['imageId']==worker
            source=scoped('state')['employees'][0];assert not source.get('migration') and source['status']=='running'
            print('PASS Chrome preflight, source still running and no migration record')
            source_start=docker('inspect','-f','{{.State.StartedAt}}',ids[0])
            move=click60('move');request['requestId']=move.pop('requestId')
            assert move['stage']=='preparing' and scoped('nodeMigrate',**request)==move,move
            cycle();assert scoped('state')['employees'][0]['status']=='running'
            docker('exec',dest,'/node','-server','https://server:8080','-state','/destination','-ca','/ca','-policy','/destination/policy','-once')
            assert docker('inspect','-f','{{.State.StartedAt}}',ids[0])==source_start
            move=scoped('nodeMigrate',**request)
            if bad60:
                item=scoped('state')['employees'][0];assert item['migration']['errorCode']=='IMAGE_DIGEST' and item['status']=='running',item['migration']
                mid60=chat('send',text='NODE-PROBE after refusal')['id']
                for _ in range(40):
                    hits=[x for x in chat('history')['rows'] if x['quote']==mid60 and x['author']==key]
                    if hits:break
                    time.sleep(.6)
                assert len(hits)==1 and not docker('ps','-aq','--filter','label=de.node='+dest_id)
                print('PASS corrupt archive denied before pause, live source replied once');return
            print('PASS target image prepared before source pause, simulated lookup miss:',miss60)
        else:move=scoped('nodeMigrate',**request)
        assert move['stage']=='pausing'
        assert scoped('nodeMigrate',**request)==move
        try:scoped('resume',id=key)
        except RuntimeError as ex:assert 'NODE_BUSY' in str(ex)
        else:raise AssertionError('concurrent resume admitted')
        state('paused');item=scoped('state')['employees'][0]
        assert item['nodeId']==node_id and item['migration']==dict(migrationId=move['migrationId'],sourceNode=node_id,targetNode=target['nodeId'],stage='stopping' if freeze else 'paused',errorCode='')
        assert scoped('nodeMigrate',**request)['stage']==item['migration']['stage']
        if freeze:
            cycle()
            finished=scoped('state')['employees'][0]
            initial:dict=dict(item['migration'],stage='copying' if copy23 else 'stopped')
            if copy23:initial['transfer']=dict(phase='upload',received=0,servedThrough=0,total=None)
            assert finished['nodeId']==node_id and finished['migration']==initial,finished['migration']
            assert docker('inspect','-f','{{.State.Status}} {{.HostConfig.RestartPolicy.Name}}',ids[0])=='exited no'
            assert scoped('nodeMigrate',**request)['stage']==finished['migration']['stage']
            if copy23:
                if cutover:backlog=chat('send',text='NODE-PROBE during')['id']
                assert dest!=agent
                def interrupt(fn,node,side):
                    try:fn()
                    except RuntimeError:pass
                    else:raise AssertionError('expected lost response')
                    def indices():return json.loads(docker('exec',cid,'python3','-IB','-c',f"import json;print(json.dumps(list(map(int,open('/data/{side}')))))"))
                    assert indices()==[0,1,2],indices()
                    warning=scoped('state')['employees'][0]['migration']
                    assert warning.get('stalled') and warning['stage']=='copying' and warning['errorCode']==('UPLOAD_TIMEOUT' if side=='up' else 'DOWNLOAD_TIMEOUT'),warning
                    report=warning['transfer'];assert report['received' if side=='up' else 'servedThrough']==3,report
                    if rc60:click60(side)
                    print('PASS simulated idle clock',warning['errorCode'],report)
                    docker('restart','-t','1',node)
                    fn();parts=indices();assert parts[:4]==[0,1,2,2] and parts[3:]==list(range(2,len(parts)-1)),parts
                    print('PASS lost response and agent restart',side,parts,flush=True)
                if resume23:interrupt(cycle,agent,'up')
                else:cycle()
                progress=scoped('state')['employees'][0]['migration'];transfer=progress['transfer']
                assert progress==dict(finished['migration'],transfer=transfer)
                assert transfer['phase']=='download' and transfer['received']==transfer['total']>0 and transfer['servedThrough']==0,transfer
                def target_cycle():docker('exec',dest,'/node','-server','https://server:8080','-state','/destination','-ca','/ca','-policy','/destination/policy','-once')
                if abort23:
                    cancel=dict(id=key,migrationId=move['migrationId'])
                    if claimed:
                        try:target_cycle()
                        except RuntimeError:pass
                        else:raise AssertionError('expected lost import receipt')
                        target_id=docker('ps','-aq','--filter','label=de.node='+dest_id)
                        assert target_id and docker('inspect','-f','{{.State.Status}} {{.HostConfig.RestartPolicy.Name}}',target_id)=='created no'
                    result=click60('abort') if rc60 else scoped('nodeAbortMigration',**cancel);assert result['stage']==('isolating' if claimed else 'restoring')
                    assert scoped('nodeAbortMigration',**cancel)==result
                    if claimed:
                        cycle();assert docker('inspect','-f','{{.State.Status}}',ids[0])=='exited'
                        assert scoped('state')['employees'][0]['migration']['stage']=='isolating'
                        if reject:
                            # QA only: expected CPU does not match the existing unstarted destination.
                            docker('exec',dest,'python3','-IB','-c',"import json;p='/destination/policy';a=json.load(open(p));a['nanoCPUs']=500000000;json.dump(a,open(p,'w'))")
                            target_cycle();failed=scoped('state')['employees'][0]
                            assert failed['migration']['stage']=='unknown' and failed['migration']['errorCode']=='ISOLATION_FAILED',failed['migration']
                            try:scoped('nodeAbortMigration',**cancel)
                            except RuntimeError as ex:assert 'TOO_LATE' in str(ex)
                            else:raise AssertionError('unsafe retry accepted')
                            cycle();assert docker('inspect','-f','{{.State.Status}}',ids[0])=='exited'
                            assert docker('inspect','-f','{{.State.Status}}',target_id)=='created'
                            print('PASS isolation mismatch rejected, retry blocked, source exited and target never started');return
                        target_cycle();assert scoped('state')['employees'][0]['migration']['stage']=='restoring'
                        print('PASS no source start before signed destination fence')
                    else:
                        target_cycle();assert not docker('ps','-aq','--filter','label=de.node='+dest_id)
                    assert scoped('state')['employees'][0]['status']=='paused'
                    cycle();restored=scoped('state')['employees'][0]
                    assert restored['status']=='running' and restored['nodeId']==node_id and restored['migration']['stage']=='cancelled',restored['migration']
                    assert scoped('nodeAbortMigration',**cancel)['stage']=='cancelled'
                    assert docker('inspect','-f','{{.State.Status}} {{.HostConfig.RestartPolicy.Name}}',ids[0])=='running unless-stopped'
                    after=chat('send',text='NODE-PROBE after abort')['id']
                    for _ in range(50):
                        rows=chat('history')['rows'];counts=[sum(r['quote']==msg and r['author']==key and 'NODE-VERIFIED' in r['body'] for r in rows) for msg in (mid,backlog,after)]
                        if counts==[1,1,1]:break
                        time.sleep(1)
                    assert counts==[1,1,1],counts
                    scoped('pause',id=key);state('paused');scoped('resume',id=key);state('running')
                    if claimed:assert docker('inspect','-f','{{.State.Status}} {{.HostConfig.RestartPolicy.Name}}',target_id)=='created no'
                    print('PASS abort, idempotent, source running unless-stopped, destination inactive, 3 unique replies')
                    return
                def crash_cycle(code):
                    nonlocal url,session
                    try:target_cycle()
                    except RuntimeError:pass
                    for _ in range(20):
                        if docker('inspect','-f','{{.State.Status}}',cid)=='exited':break
                        time.sleep(.5)
                    assert docker('inspect','-f','{{.State.ExitCode}}',cid)==str(code),code
                    assert docker('inspect','-f','{{.State.Status}}',ids[0])=='exited'
                    docker('start',cid);healthy(cid)
                    url='https://'+docker('port',cid,'8080/tcp');session=''
                    session=api('login',username='admin',password=password)['session']
                    print('PASS DE-Server restart after crash',code,flush=True)
                if resume23:interrupt(target_cycle,dest,'down')
                elif recover:crash_cycle(81)
                else:target_cycle()
                verified=scoped('state')['employees'][0]
                assert verified['nodeId']==node_id and verified['migration']==dict(item['migration'],stage='activating' if cutover else 'verified'),verified['migration']
                new=docker('ps','-aq','--filter','label=de.node='+dest_id).splitlines();assert len(new)==1
                assert docker('inspect','-f','{{.State.Status}} {{.HostConfig.RestartPolicy.Name}}',new[0])=='created no'
                assert docker('inspect','-f','{{.State.Status}}',ids[0])=='exited'
                if cutover:
                    if recover:
                        crash_cycle(82)
                        pending=scoped('state')['employees'][0]
                        assert pending['nodeId']==node_id and pending['migration']['stage']=='activating'
                        assert docker('inspect','-f','{{.State.Status}}',new[0])=='running'
                        started=docker('inspect','-f','{{.State.StartedAt}}',new[0])
                        crash_cycle(83)
                        assert docker('inspect','-f','{{.State.StartedAt}}',new[0])==started
                    else:target_cycle()
                    done=scoped('state')['employees'][0]
                    assert done['migration']['stage']=='complete' and done['status']=='running' and done['nodeId']==dest_id,done['migration']
                    assert scoped('nodeMigrate',**request)['stage']=='complete'
                    if resume23:
                        assert docker('exec',new[0],'python3','-IB','-c',digest_script)==before_digest
                        print('PASS transfer byte digest after upload and download restart',before_digest)
                    after=chat('send',text='NODE-PROBE after')['id']
                    for _ in range(55):
                        rows=chat('history')['rows']
                        counts=[sum(r['quote']==msg and r['author']==key and 'NODE-VERIFIED' in r['body'] for r in rows) for msg in (mid,backlog,after)]
                        if counts==[1,1,1]:break
                        time.sleep(1)
                    assert counts==[1,1,1],counts
                    for op,status in [('pause','paused'),('resume','running')]:
                        scoped(op,id=key);target_cycle();row=scoped('state')['employees'][0]
                        assert row['status']==status and row['nodeId']==dest_id
                    assert docker('inspect','-f','{{.State.Status}}',ids[0])=='exited'
                    assert docker('inspect','-f','{{.State.Status}}',new[0])=='running'
                    rows=chat('history')['rows']
                    assert all(sum(r['quote']==msg and r['author']==key for r in rows)==1 for msg in (mid,backlog,after))
                    print('PASS signed cutover, destination owns pause/resume, 3 unique quoted replies, source remains stopped')
                    return
                print('PASS separate source and target agents, encrypted relay, target verified and fenced, owner unchanged')
            print('PASS signed freeze, source exited, restart disabled, original placement retained')
        print('PASS signed source pause, two identities, request replay, concurrent resume blocked, no premature cutover')

if __name__=='__main__':
    assert docker('context','show')=='desktop-linux'
    node_id=dest_id=None
    with tempfile.TemporaryDirectory(dir=ROOT/'.de16',prefix=tag) as tmp:
        docker('network','create','--internal',tag)
        try:
            docker('network','create','--internal',tag+'-im')
            docker('network','create',tag+'-admin')
            if pool42 and not auto42:docker('network','create','--internal',tag+'-second')
            main(Path(tmp))
        finally:
            for cid in docker('ps','-aq','--filter','label=qa.scope='+tag).splitlines():docker('rm','-fv',cid)
            for node_id in filter(None,(node_id,dest_id)):
                for cid in docker('ps','-aq','--filter','label=de.node='+node_id).splitlines():docker('rm','-fv',cid)
                for vol in docker('volume','ls','-q','--filter','label=de.node='+node_id).splitlines():docker('volume','rm',vol)
            docker('network','rm',tag)
            if auto42 and node_id:
                for net in docker('network','ls','-q','--filter','label=de.node='+node_id).splitlines():docker('network','rm',net)
            if pool42 and not auto42:docker('network','rm',tag+'-second')
            docker('network','rm',tag+'-admin')
            docker('network','rm',tag+'-im')
            private=Path(tmp+'-private')
            if private.exists():
                for item in ('wrap','wrap2','wrap3','peer.crt','peer.key','edge.key','edge.crt'):(private/item).unlink(missing_ok=True)
                private.rmdir()
