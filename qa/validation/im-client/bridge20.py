"""Called only by TestIMLocalBridge. Real Go OAuth handlers, disposable IM/DSH."""
import json,os,sys,secrets,time,threading,http.client,urllib.parse as url
from resident_e2e import Trial,ROOT,sales_model
from playwright.sync_api import sync_playwright
sys.path.insert(0,str(ROOT/'de-server/tenant'))
import im_sso17 as sso,member16 as web
org,user=input().split()
def call(payload):
    print(json.dumps(payload),flush=True);return json.loads(input())
def log(*args):print(*args,file=sys.stderr,flush=True)
tools=os.getenv('DE_IM_FILE_QA')=='1'
relay=os.getenv('DE_IM_RELAY')=='1'
from team_native16 import Team
t=Team(None) if relay else Trial(None);t.env['DE_LOCAL_MODELS']='qwen3:4b' if tools else sales_model.MODEL;key=secrets.token_hex(32);os.environ['DE_IM_SIGNING_KEY']=key
services={k:dict(image=t.docker('image','inspect','-f','{{.Id}}','weyai-de16-'+r+':'+('work20' if r in ('worker','im') else 'native20'))) for k,r in [('server','server'),('member','server'),('worker1','worker'),('im','im')]}
if relay:services['worker2']=dict(services['worker1'])
services['im'].update(networks=['default','web'],ports=['127.0.0.1:0:8080','127.0.0.1:0:8090'],environment=dict(DE_IM_SIGNING_KEY=key))
t.overlay=json.dumps(dict(services=services));t.env['DE_MODEL_URL']='http://host.docker.internal:18673'
proxy=None
hold=os.getenv('DE_IM_STALE')=='1'
barrier=tuple(threading.Event() for _ in range(3)) if hold else None
if hold or os.getenv('DE_IM_FIRST_FAILURE')=='1':
    assert not tools and not os.getenv('DE_IM_PEER')
    sys.path.insert(0,str(ROOT/'qa/validation/im-client'))
    from recovery20 import fault_once,fail_first
    proxy,seen=fault_once(barrier);t.env['DE_MODEL_URL']='http://host.docker.internal:'+str(proxy.server_port)
trace=None
if os.getenv('DE_IM_COPY')=='1':
    from resident_e2e import observer
    from types import SimpleNamespace
    assert tools and relay and proxy is None
    class LocalTrace(list):model='qwen3:4b'
    t.trace=LocalTrace()
    trace=observer(SimpleNamespace(port=18673),t.trace)
    t.env['DE_MODEL_URL']=trace.__enter__()
try:
    t.up();t.admin=secrets.token_hex(18)
    t.docker('exec','-i',t.ids['server'],'python3','-B','/enterprise/login16.py',stdin=t.admin)
    t.admin=t.api('login',username='admin',password=t.admin)['session']
    tenant=t.api('createTenant',name='IM QA')['id']
    t.tenant=tenant
    def admin(op,**kw):return t.api(op,tenantId=tenant,**kw)
    dep=admin('createDepartment',name='QA')['id'];owner=admin('createMember',name='QA',department=dep)['id']
    if hold:leaving=admin('createMember',name='Leaving',department=dep)['id']
    if os.getenv('DE_IM_GROUP')=='1':
        teammates=[admin('createMember',name=name,department=dep)['id'] for name in ('Alex','Bea')]
        invited=admin('createMember',name='Cora',department=dep)['id']
    assert admin('bindWey',id=owner,orgId=org,userId=user)['sync']=='synced'
    employee=admin('onboard',name='Lin',role='Sales',owner=owner,modelName=t.env['DE_LOCAL_MODELS'],plugins=[])['id']
    second_employee=admin('onboard',name='Xia',role='Finance',owner=owner,modelName=t.env['DE_LOCAL_MODELS'],plugins=[])['id'] if relay else None
    port=int(t.compose('port','im','8080').split(':')[-1]);log('provisioned')
    sys.path.insert(0,str(ROOT/'qa/validation/im-client'))
    import member_native as native
    native.IM=('127.0.0.1',int(t.compose('port','im','8090').split(':')[-1]))
    native.WEB_ROOT=ROOT/'dist/im20-lf'/('dist-work' if os.getenv('DE_IM_WORK')=='1' else 'dist-offline' if os.getenv('DE_IM_NOTIFY')=='1' else 'dist-layout' if os.getenv('DE_IM_LAYOUT')=='1' else 'dist')
    sso.HTTPConnection=web.HTTPConnection=lambda host,p,timeout:http.client.HTTPConnection('127.0.0.1',port,timeout=timeout)
    sso.exchange=call
    server='https://127.0.0.1:18774'
    sso.ORIGIN=web.ORIGIN=server
    srv=web.ThreadingHTTPServer(('127.0.0.1',18774),web.handler(server.replace('18772','18774')))
    import ssl,tempfile,subprocess
    with tempfile.TemporaryDirectory(dir=ROOT/'dist') as tmp:
        subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-keyout','key.pem','-out','cert.pem','-days','1','-subj','/CN=127.0.0.1','-addext','subjectAltName=IP:127.0.0.1'],cwd=tmp,check=True,stderr=subprocess.DEVNULL)
        ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.load_cert_chain(tmp+'/cert.pem',tmp+'/key.pem')
        srv.socket=ctx.wrap_socket(srv.socket,server_side=True)
    threading.Thread(target=srv.serve_forever,daemon=True).start()
    peer=None
    if os.getenv('DE_IM_PEER')=='1':
        native_server=web.ThreadingHTTPServer(('127.0.0.1',18772),web.handler(server))
        threading.Thread(target=native_server.serve_forever,daemon=True).start()
    if os.getenv('DE_IM_REMOTE')=='1':
        from pathlib import Path
        import socket
        before=socket.create_connection(('127.0.0.1',18672),timeout=4);before.close()
        with tempfile.TemporaryDirectory(dir=ROOT/'dist') as certdir:
            folder=Path(certdir)
            subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-keyout','key.pem','-out','cert.pem','-days','1','-subj','/CN=host.docker.internal','-addext','subjectAltName=DNS:host.docker.internal'],cwd=folder,check=True,stderr=subprocess.DEVNULL)
            ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.load_cert_chain(folder/'cert.pem',folder/'key.pem')
            os.environ['DE_IM_CALLBACK_MODE']='remote'
            remote=web.ThreadingHTTPServer(('127.0.0.1',18775),web.handler('https://host.docker.internal:18775'))
            remote.socket=ctx.wrap_socket(remote.socket,server_side=True);threading.Thread(target=remote.serve_forever,daemon=True).start()
            cmd=['docker','run','--rm','-i','--read-only','--cap-drop=ALL','--security-opt=no-new-privileges','--network',t.project+'_web','--add-host','host.docker.internal:host-gateway','-e','NODE_EXTRA_CA_CERTS=/qa/ca.pem']
            for file,dest in [(folder/'cert.pem','ca.pem'),(ROOT/'de-im/client/auth.cjs','auth.cjs'),(ROOT/'de-im/client/loopback.cjs','loopback.cjs'),(ROOT/'qa/validation/im-client/remote20.cjs','remote20.cjs')]:
                cmd+=['--mount','type=bind,source='+file.as_posix()+',target=/qa/'+dest+',readonly']
            cmd+=['--entrypoint','node',services['im']['image'],'/qa/remote20.cjs']
            with subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,encoding='utf8') as client:
                assert client.stdout and client.stdin
                line=client.stdout.readline();assert line,'no handoff'
                payload=json.loads(line);assert payload['client_id']=='weyai-im-desktop'
                cb=url.urlsplit(call({k:payload[k] for k in ('client_id','redirect_uri','state','code_challenge','code_challenge_method')})['redirect'])
                client.stdin.write(cb.query+'\n');client.stdin.flush();assert client.wait(timeout=55)==0
            remote.shutdown();remote.server_close()
        srv.shutdown();srv.server_close();sys.exit(0)
    if os.getenv('DE_IM_RESTART')=='1':
        assert os.getenv('DE_IM_PEER')=='1' and os.getenv('DE_IM_NOTIFY')=='1'
        second=admin('createMember',name='Second',department=dep)['id']
        peer=subprocess.Popen(['node','qa/validation/im-client/restart20.cjs'],stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,text=True,encoding='utf8')
        assert peer.stdout
        for i,who in enumerate([owner,second,owner]):
            line=peer.stdout.readline();assert line,'peer ended before login'
            if i:
                prior=owner if i==1 else second
                assert admin('bindWey',id=prior,orgId='',userId='')['sync']=='synced'
                assert admin('bindWey',id=who,orgId=org,userId=user)['sync']=='synced'
            payload=json.loads(line);assert payload['client_id']=='weyai-im-desktop'
            cb=url.urlsplit(call({k:payload[k] for k in ('client_id','redirect_uri','state','code_challenge','code_challenge_method')})['redirect'])
            from contextlib import closing
            with closing(http.client.HTTPConnection('127.0.0.1',18772,timeout=18)) as client:
                client.request('GET',cb.path+'?'+cb.query);assert client.getresponse().status==200
        assert peer.wait(timeout=70)==0
        native_server.shutdown();native_server.server_close();srv.shutdown();srv.server_close()
        log('PASS restart identity A/B/A');sys.exit(0)
    with sync_playwright() as pw:
        b=pw.chromium.launch(channel='chrome');p=b.new_page(ignore_https_errors=True);p.set_default_timeout(16000)
        p.on('pageerror',lambda exc:log('JS',type(exc).__name__,str(exc)[:80]))
        p.on('response',lambda r:log('http',r.status,url.urlsplit(r.url).path) if '/api/' in r.url or '/sso/' in r.url else None)
        frames=[];work=[]
        def observe(data):
            event=json.loads(data);frames.append(event.get('type'))
            if event.get('type')=='de.work':work.append(event)
        def socket(ws):
            ws.on('framereceived',observe)
            ws.on('close',lambda _:frames.append('closed'))
        p.on('websocket',socket)
        p.context.route('https://**/*',lambda route:route.continue_() if route.request.url.startswith(server+'/') else route.abort())
        if os.getenv('DE_IM_RECOVERY')=='1':
            p.add_init_script("window.WebSocket=class extends WebSocket{constructor(...args){super(...args);window.qaSocket=this}}")
        assert p.goto(server).ok
        with p.expect_response('**/sso/start') as ev:p.get_by_text('使用 WeyToken 登录').click()
        query=url.parse_qs(url.urlsplit(ev.value.json()['url']).query)
        args={k:query[k][0] for k in ('client_id','redirect_uri','state','code_challenge','code_challenge_method')}
        assert args['client_id']=='weyai-im-web'
        cb=url.urlsplit(call(args)['redirect'])
        with p.expect_response('**/api/conversations') as conv:
            assert p.request.get(server+cb.path+'?'+cb.query).ok
        rooms=conv.value.json();direct=next(c for c in rooms if employee in c['members'] and c['kind']=='direct')
        auth=conv.value.request.all_headers()['authorization'];headers={'Authorization':auth,'X-Company-Id':tenant}
        log('authorized',len(rooms),'rooms')
        endpoint=server+'/api/conversations/'+direct['id']+'/messages'
        p.get_by_text('通讯录',exact=True).first.click()
        with p.expect_response(lambda r:r.url.startswith(endpoint) and r.request.method=='GET') as history:
            p.get_by_text('Lin',exact=True).first.locator('..').get_by_text('查看会话').click() if relay else p.get_by_text('查看会话').first.click()
        assert history.value.ok
        p.wait_for_timeout(1200);assert 'hello' in frames,frames
        marker='QA'+secrets.token_hex(3).upper()
        box=p.locator('.rich-input[contenteditable=true]').first
        if os.getenv('DE_IM_PEER')=='1':
            peer=subprocess.Popen(['node','qa/validation/im-client/desktop-peer.cjs'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,encoding='utf8')
            assert peer.stdin is not None and peer.stdout is not None
            payload=json.loads(peer.stdout.readline());assert payload['client_id']=='weyai-im-desktop'
            cb=url.urlsplit(call({k:payload[k] for k in args})['redirect'])
            assert p.request.get('http://127.0.0.1:18772'+cb.path+'?'+cb.query).ok
            assert peer.stdout.readline().strip()=='ready';log('desktop authorized')
        previous=set()
        if proxy and not hold:
            previous=fail_first(t,p,box,endpoint,headers,employee,seen,log)
            frames.clear()
        if os.getenv('DE_IM_GROUP')=='1':
            p.get_by_role('button',name='发起群聊').click()
            dialog=p.get_by_role('dialog',name='发起群聊');dialog.wait_for()
            assert dialog.get_by_text('Lin',exact=True).count()==0
            dialog.get_by_label('群名称').fill('QA 项目组')
            dialog.get_by_text('Alex',exact=True).click()
            create=dialog.get_by_role('button',name='创建群聊');assert create.is_disabled()
            dialog.get_by_text('Bea',exact=True).click()
            with p.expect_response(lambda r:r.url==server+'/api/conversations' and r.request.method=='POST') as made:create.click()
            assert made.value.ok;team=made.value.json();assert set(team['members'])=={owner,*teammates}
            log('proof created',team['id']);dialog.wait_for(state='hidden')
            team_url=server+'/api/conversations/'+team['id']+'/messages'
            p.locator('main header').filter(has_text='QA 项目组').first.wait_for()
            p.get_by_role('button',name='群成员',exact=True).click()
            panel=p.get_by_role('dialog',name='管理群成员');panel.wait_for()
            target=panel.get_by_text('Cora',exact=True).locator('..')
            def roster():
                return set(next(c['members'] for c in p.request.get(server+'/api/conversations',headers=headers).json() if c['id']==team['id']))
            with p.expect_response('**/members') as event:target.get_by_text('邀请',exact=True).click()
            assert event.value.ok and roster()=={owner,*teammates,invited}
            target.get_by_text('移除',exact=True).click();target.get_by_text('取消',exact=True).click();assert invited in roster()
            target.get_by_text('移除',exact=True).click()
            with p.expect_response('**/members') as event:target.get_by_text('确认移除',exact=True).click()
            assert event.value.ok and roster()=={owner,*teammates}
            panel.get_by_text('关闭',exact=True).click();log('PASS creator UI: invite, cancel, remove, readback')
            box.fill('项目组内部测试')
            with p.expect_response(lambda r:r.url==team_url and r.request.method=='POST') as written:box.press('Enter')
            message=written.value.json()['id']
            p.locator('[data-msg-id="'+message+'"]').wait_for()
            assert admin('sync')['sync']=='synced'
            history=p.request.get(team_url,headers=headers).json();assert sum(x['id']==message for x in history)==1 and roster()=={owner,*teammates}
            assert peer and peer.stdin and peer.stdout
            peer.stdin.write(message+'\n');peer.stdin.flush();assert peer.stdout.readline().strip()=='group-ok'
            log('PASS group UI and resync',message)
            p.get_by_text('通讯录',exact=True).first.click();p.get_by_text('Lin',exact=True).first.locator('..').get_by_text('查看会话').click() if relay else p.get_by_text('查看会话').first.click()
            frames.clear()
        reverse=os.getenv('DE_IM_REVERSE')=='1'
        if reverse:
            assert peer and peer.stdin and peer.stdout and tools and os.getenv('DE_IM_UPLOAD')=='1'
            peer.stdin.write(marker+'\n');peer.stdin.flush();mid=peer.stdout.readline().strip();assert mid.startswith('m-')
        else:
            if os.getenv('DE_IM_UPLOAD')=='1':
                assert tools
                box.fill('请使用 read 读取本条附件，提取订单号，用 write 创建 result.txt，内容只写订单号本身，不要换行。最后只回复文件名 result.txt。')
                with p.expect_file_chooser() as picker:p.locator('input[aria-label=选择文本附件] + button').click()
                picker.value.set_files(dict(name='source.txt',mimeType='text/plain',buffer=('订单号：'+marker).encode()))
                p.get_by_text('source.txt',exact=True).first.wait_for()
                p.locator('main [role=listitem]').filter(has_text='text/plain').last.wait_for()
                log('proof selected ready',len(box.inner_text()))
                assert marker not in p.evaluate('JSON.stringify(localStorage)')
                assert marker not in box.inner_text()
            else:
                box.fill(('请在工作区创建 result.txt，文件内容只能是 '+marker+'，不要换行。必须实际使用 write 工具，完成后只回复文件名 result.txt。') if tools else '请原样重复以下字符串，不要解释或介绍自己：'+marker)
            if os.getenv('DE_IM_DROP_ACK')=='1':
                accepted=[]
                def drop(route):
                    if route.request.method!='POST':return route.continue_()
                    response=route.fetch(max_retries=0,timeout=15000);assert response.ok
                    accepted.append((route.request.post_data_json,response.json()['id']))
                    route.abort('connectionreset')
                p.route(endpoint,drop)
                with p.expect_event('requestfailed',predicate=lambda req:req.url==endpoint and req.method=='POST') as failed:box.press('Enter')
                assert len(accepted)==1 and failed.value.failure
                p.unroute(endpoint,drop);body,mid=accepted[0]
                assert body['clientId'] and p.request.post(endpoint,data=body,headers=headers).json()['id']==mid
                log('proof ACK dropped after commit, stable retry',mid)
            else:
                with p.expect_response(lambda r:r.url==endpoint and r.request.method=='POST') as ev:box.press('Enter')
                sent=ev.value;assert sent.ok,sent.status
                body=sent.request.post_data_json;assert body['clientId']
                mid=sent.json()['id'];assert p.request.post(endpoint,data=body,headers=headers).json()['id']==mid
        log('sent',mid)
        check_read=os.getenv('DE_IM_READ')=='1'
        if check_read:p.get_by_text('知识库',exact=True).first.click()
        if tools:
            from delivery20 import check_delivery
            check_delivery(t,p,server,endpoint,headers,employee,mid,marker,frames,log)
            if peer:
                assert peer.stdin is not None
                if reverse:
                    assert peer.stdout is not None
                    peer.stdin.write('delivered\n');peer.stdin.flush();assert peer.stdout.readline().strip()=='downloaded'
                    assert admin('retire',id=employee)['status']=='retired'
                    p.get_by_text('员工已离职，此会话仅供查阅').wait_for()
                    assert p.request.post(endpoint,data={'clientId':'revoked','body':'deny'},headers=headers).status==403
                    assert len(p.request.get(endpoint,headers=headers).json())==3
                else:
                    peer.stdin.write(marker+'\n');peer.stdin.flush()
                code=peer.wait(timeout=45);log('proof desktop process exit',code);assert code==0
                native_server.shutdown();native_server.server_close()
        else:
            end=time.monotonic()+75
            while time.monotonic()<end and frames.count('message.new')<2:p.wait_for_timeout(250)
            rows=[x for x in p.request.get(endpoint,headers=headers).json() if x['id'] not in previous];log('frames',frames[:10],len(rows))
            assert sum(x['id']==mid for x in rows)==1 and frames.count('message.new')>=2
            replies=[x for x in rows if x['id']!=mid];assert len(replies)==1
            reply=replies[0];log('reply',reply['id'],reply.get('authorId')==employee,marker in reply['body'],list(reply)[:24])
            assert reply.get('authorId')==employee and marker in reply['body']
            if proxy and not hold:
                assert len(seen)==2 and reply['quotedMessageId']==mid
                count=t.docker('exec',t.ids['worker1'],'python3','-IB','-c',"import sqlite3;d=sqlite3.connect('file:/data/employee/requests.sqlite?mode=ro',uri=True);print(d.execute('select count(*) from direct_inbox').fetchone()[0])")
                assert count=='2';log('PASS first failure recovered',len(seen),count)
            if check_read:
                def unread():return next(x['unreadCount'] for x in p.request.get(server+'/api/conversations',headers=headers).json() if x['id']==direct['id'])
                log('proof background unread',unread(),frames)
                assert unread()==1
            row=p.locator('[data-msg-id="'+reply['id']+'"]')
            if not check_read:row.wait_for();assert marker in row.inner_text()
            if peer:
                assert peer.stdin is not None and peer.stdout is not None
                recovery=os.getenv('DE_IM_RECOVERY')=='1' and not check_read
                if recovery:
                    assert p.locator('[data-msg-id="'+mid+'"]').count()==1
                    p.context.set_offline(True)
                    p.evaluate('window.qaSocket.close()')
                    p.wait_for_timeout(650);assert frames[-1]=='closed',frames
                peer.stdin.write(marker+'\n');peer.stdin.flush();second=peer.stdout.readline().strip();assert second.startswith('m-')
                if recovery:
                    assert peer.wait(timeout=105)==0
                    assert frames.count('message.new')==2 and frames[-1]=='closed',frames
                    log('proof offline',second,frames)
                    with p.expect_response(lambda r:r.url.startswith(endpoint) and r.request.method=='GET',timeout=20000) as backfill:
                        p.context.set_offline(False);p.bring_to_front()
                    assert backfill.value.ok
                    rows=backfill.value.json();assert len(rows)==4
                    last=next(x for x in rows if x.get('quotedMessageId')==second and x['authorId']==employee)
                    for item in rows:
                        node=p.locator('[data-msg-id="'+item['id']+'"]');node.wait_for();assert node.count()==1
                    assert marker in last['body'] and frames.count('hello')>=2 and frames.count('message.new')==2
                    audit=t.docker('exec',t.ids['worker1'],'python3','-IB','-c',"import sqlite3;d=sqlite3.connect('file:/data/employee/requests.sqlite?mode=ro',uri=True);print(d.execute('select count(*) from direct_inbox').fetchone()[0])")
                    assert audit=='2',audit
                    log('PASS recovered history',last['id'],frames,'inbox',audit)
                else:
                    end=time.monotonic()+65
                    while time.monotonic()<end and frames.count('message.new')<4:p.wait_for_timeout(300)
                    rows=p.request.get(endpoint,headers=headers).json()
                    if os.getenv('DE_IM_RELOGIN')=='1':
                        again=json.loads(peer.stdout.readline());assert again['client_id']=='weyai-im-desktop' and again['state']!=payload['state']
                        cb=url.urlsplit(call({k:again[k] for k in args})['redirect'])
                        assert p.request.get('http://127.0.0.1:18772'+cb.path+'?'+cb.query).ok
                    assert peer.wait(timeout=80)==0 and frames.count('message.new')==4
                if check_read:
                    assert 'de.read' in frames and unread()==0,(frames,unread())
                    p.get_by_text('消息',exact=True).first.click();row.wait_for();assert marker in row.inner_text()
                    log('PASS same account read',frames.count('de.read'),unread())
                assert len(rows)==4 and sum(x['id']==second for x in rows)==1
                assert len([x for x in rows if x['authorId']==employee and marker in x['body']])==2
                log('PASS desktop to web',second,len(rows),frames.count('message.new'))
                native_server.shutdown();native_server.server_close()
        if os.getenv('DE_IM_WORK')=='1':
            p.wait_for_timeout(700)
            states=[x['state'] for x in work if x['origin']==mid and x['conversationId']==direct['id']]
            log('proof work',states)
            if not states:
                import re
                for service in ['worker1','im']:
                    messages=t.compose('logs','--no-color','--tail','140',service)
                    log('proof diagnostics',service,re.findall(r'WORK_STATE_UNAVAILABLE [a-z]+|WORK_EVENT_UNAVAILABLE|/de-work failed [^\n]{1,100}',messages))
                log('proof persisted',[x.get('workState') for x in p.request.get(endpoint,headers=headers).json()])
            assert states==['running','completed'],states
            if previous:assert [x['state'] for x in work if x['origin'] in previous]==['running','failed']
            stored=p.request.get(endpoint,headers=headers).json()
            assert [x.get('workState') for x in stored if x['authorId']==owner]==(['failed','completed'] if previous else ['completed']*(2 if peer else 1))
            for x in stored:
                if x['authorId']==owner:
                    p.locator('[data-msg-id="'+x['id']+'"] [data-work="'+x['workState']+'"]').wait_for()
            log('PASS Worker status, history and UI')
        if os.getenv('DE_IM_LAYOUT')=='1':
            from layout20 import inspect_layout
            inspect_layout(p,ROOT,log)
        if hold:
            from mention20 import stale
            stale(t,p,server,rooms,employee,headers,log,barrier,leaving,admin)
        if os.getenv('DE_IM_MENTION')=='1':
            from mention20 import check
            check(t,p,server,rooms,employee,headers,log,second_employee)
        if os.getenv('DE_IM_ARCHIVE')=='1':
            assert not tools and not peer
            search=p.locator('aside input').first
            for retired in (False,True):
                if retired:
                    assert admin('retire',id=employee)['status']=='retired'
                    p.get_by_text('员工已离职，此会话仅供查阅').wait_for()
                    assert box.count()==0
                    assert p.request.post(endpoint,data={'body':'deny','clientId':'archived'},headers=headers).status==403
                    assert len(p.request.get(endpoint,headers=headers).json())==2
                with p.expect_response('**/api/search?*') as hits:search.fill(marker)
                assert hits.value.ok and any(x['id']==mid for x in hits.value.json()['messages'])
                p.locator('aside button[data-search-idx]').first.click()
                p.locator('[data-msg-id="'+reply['id']+'"]').wait_for()
                log('PASS search, retired=',retired)
        p.get_by_text('知识库',exact=True).first.click();p.get_by_text('暂无已授权的知识库').wait_for()
        closed=frames.count('closed')
        assert admin('setMember',id=owner,active=False)['sync']=='synced'
        p.wait_for_timeout(1800);assert frames.count('closed')>closed and p.request.get(endpoint,headers=headers).status in (401,403)
        log('PASS native React, WS, reply, dedupe, revoked');b.close()
    srv.shutdown();srv.server_close()
finally:
    if trace:trace.__exit__(None,None,None)
    if proxy:proxy.shutdown();proxy.server_close()
    t.compose('down','-v');log('cleanup',t.project)
