"""Called only by TestIMLocalBridge. Real Go OAuth handlers, disposable IM/DSH."""
import json,os,sys,secrets,time,threading,http.client,urllib.parse as url
from resident_e2e import Trial,ROOT,sales_model
from playwright.sync_api import sync_playwright
sys.path.insert(0,str(ROOT/'de-server/tenant'))
import im_sso17 as sso,member16 as web
if os.environ.get('DE_IM_NATIVE_QA')=='1':
    import runpy
    runpy.run_path(str(ROOT/'qa/validation/im-client/bridge20.py'),run_name='__main__')
    sys.exit(0)
org,user=input().split()
def call(payload):
    print(json.dumps(payload),flush=True);return json.loads(input())
def log(*args):print(*args,file=sys.stderr,flush=True)
t=Trial(None);key=secrets.token_hex(32);os.environ['DE_IM_SIGNING_KEY']=key
services={k:dict(image=t.docker('image','inspect','-f','{{.Id}}','weyai-de16-'+r+':'+('route17' if r=='worker' else 'im17'))) for k,r in [('server','server'),('member','server'),('worker1','worker'),('im','im')]}
services['im'].update(networks=['default','web'],ports=['127.0.0.1:0:8080'],environment=dict(DE_IM_SIGNING_KEY=key))
t.overlay=json.dumps(dict(services=services));t.env['DE_MODEL_URL']='http://host.docker.internal:18673'
try:
    t.up();t.admin=secrets.token_hex(18)
    t.docker('exec','-i',t.ids['server'],'python3','-B','/enterprise/login16.py',stdin=t.admin)
    t.admin=t.api('login',username='admin',password=t.admin)['session']
    tenant=t.api('createTenant',name='IM QA')['id']
    def admin(op,**kw):return t.api(op,tenantId=tenant,**kw)
    dep=admin('createDepartment',name='QA')['id'];owner=admin('createMember',name='QA',department=dep)['id']
    assert admin('bindWey',id=owner,orgId=org,userId=user)['sync']=='synced'
    employee=admin('onboard',name='Lin',role='Sales',owner=owner,modelName=sales_model.MODEL,plugins=[])['id']
    port=int(t.compose('port','im','8080').split(':')[-1]);log('provisioned')
    sso.HTTPConnection=web.HTTPConnection=lambda host,p,timeout:http.client.HTTPConnection('127.0.0.1',port,timeout=timeout)
    def exchange(body):
        data=call(body);log('pageCheck exchange',set(data),data==dict(org_id=org,user_id=user));return data
    sso.exchange=exchange
    import hashlib
    sub=hashlib.sha256(f'wey:{org}:{user}'.encode()).hexdigest()
    test=http.client.HTTPConnection('127.0.0.1',port,timeout=10)
    test.request('POST','/member/me','{}',{'Content-Type':'application/json','Authorization':sso.bearer(sub,'init','me')})
    res=test.getresponse();log('pageCheck lookup',res.status,res.getheader('Date'),time.asctime(time.gmtime()));test.close()
    srv=web.ThreadingHTTPServer(('127.0.0.1',0),web.Member)
    threading.Thread(target=srv.serve_forever,daemon=True).start()
    server='http://127.0.0.1:'+str(srv.server_port);web.ORIGIN=server
    with sync_playwright() as pw:
        b=pw.chromium.launch(channel='chrome');p=b.new_page();p.set_default_timeout(30000);p.on('pageerror',lambda exc:log('pageCheck',type(exc).__name__))
        b.contexts[0].route('https://**/*',lambda route:route.abort())
        for kind in ('web','desktop'):
            page=p.goto(server+('/' if kind=='web' else '/?desktop=1'));log('pageCheck',page.status,p.title(),p.locator('#start').count())
            assert page.ok
            p.locator('#start').click(timeout=35000);p.wait_for_selector('#authorize')
            query=url.parse_qs(url.urlsplit(p.get_attribute('#authorize','href')).query)
            args={k:query[k][0] for k in ('client_id','redirect_uri','state','code_challenge','code_challenge_method')}
            assert args['client_id']=='weyai-im-'+kind
            cb=url.urlsplit(call(args)['redirect'])
            with p.expect_response('**/sso/poll') as ev:
                ok=p.request.get(server+cb.path+'?'+cb.query).ok;log('pageCheck callback',ok,[v.get('error') for v in web.broker.flows.values()]);assert ok
            t.member=ev.value.json()['session'];t.ports['member']=srv.server_port
            assert t.api('me')['member']==owner;log(kind,'authorized')
            p.locator('button.session').filter(has_text='Lin').first.click()
            if kind=='web':marker='QA'+secrets.token_hex(3).upper()
            p.fill('#send textarea','请原样重复以下字符串，不要解释或介绍自己：'+marker if kind=='web' else '请只回复上一次给你的代号。')
            with p.expect_response('**/member/send') as sent:p.click('#submit')
            mid=sent.value.json()['id'];end=time.monotonic()+95
            while time.monotonic()<end:
                rows=t.api('history',employee=employee)['rows'];answers=[r for r in rows if r.get('quote')==mid and r['author']==employee]
                if answers:break
                time.sleep(1)
            log('pageCheck replies',len(answers),[marker in r['body'] for r in answers])
            assert len(answers)==1 and marker in answers[0]['body'], 'quoted reply'
            log(kind,mid,'quoted reply',answers[0]['id']);p.wait_for_function('m=>document.querySelector(".messages").innerText.includes(m)',arg=marker)
        admin('setMember',id=owner,active=False);t.api('me',status=403);log('revocation PASS');b.close()
    srv.shutdown();srv.server_close()
finally:
    t.compose('down','-v');log('cleanup',t.project)
