"""Loopback TLS relay to actual Ollama OpenAI compatibility endpoint."""
import os,sys,tempfile,threading,ssl,http.client,json,secrets,subprocess
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
root=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(root/'de-server/sales'))
from importlib import import_module
from playwright.sync_api import sync_playwright
sales_model=import_module('sales_model')
project='remoteqa'+secrets.token_hex(6)
env=dict(os.environ,DE_INTERNAL_TOKEN=secrets.token_hex(32),DE_BOOTSTRAP_TOKEN=secrets.token_hex(32),DE_MEMBER_PORT='0',DE_SERVER_PORT='0')
cmd=['docker','compose','-p',project,'-f','deploy/enterprise16/compose.yaml']
def compose(*args,source=None):
    return subprocess.run(cmd+list(args),input=source,cwd=root,env=env,text=True,check=True,stdout=subprocess.PIPE,timeout=150).stdout.strip()
def probe(source,worker='server'):
    return compose('exec','-T',worker,'python3','-B','-',source=common+source)
common="""
import json,os,urllib.request,time
from urllib.error import HTTPError
def call(token,op,**kw):
    url='http://im:8080/member/' if op in ('me','send','history') else 'http://server:8080/api/'
    req=urllib.request.Request(url+op,json.dumps(kw).encode(),{'Authorization':'Bearer '+token,'Content-Type':'application/json'})
    try:
        with urllib.request.urlopen(req,timeout=40) as res:return json.load(res)
    except HTTPError as err:return err.code
"""
key=secrets.token_hex(30);second=secrets.token_hex(30);alternate=secrets.token_hex(30);calls=[]
class Relay(BaseHTTPRequestHandler):
    def log_message(self,format,*args):pass
    def do_POST(self):
        beta=self.path=='/beta/v1/chat/completions'
        assert beta or self.path=='/v1/chat/completions'
        assert self.headers.get('Authorization')=='Bearer '+(second if beta else alternate if len(calls)==2 else key)
        data=self.rfile.read(int(self.headers['Content-Length']));body=json.loads(data)
        assert len(body['messages'])==2 and body['messages'][1]==dict(role='user',content='Say hello to Beta.' if beta else 'Say hello in Chinese.')
        assert all(s not in str(body) for s in ['PRIVATE-PROFILE','EARLIER','TestEmployee'])
        conn=http.client.HTTPConnection('127.0.0.1',model.port,timeout=55)
        conn.request('POST','/v1/chat/completions',data,{'Content-Type':'application/json'})
        response=conn.getresponse();raw=response.read();conn.close()
        assert response.status==200,response.status
        calls.append(json.loads(raw))
        self.send_response(200);self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
with tempfile.TemporaryDirectory() as d,sales_model.local() as model:
    p=Path(d);(p/'secret').write_text(key)
    subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=host.docker.internal','-addext','subjectAltName=DNS:host.docker.internal','-keyout','key.pem','-out','cert.pem'],cwd=p,check=True,stderr=subprocess.PIPE)
    tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);tls.load_cert_chain(p/'cert.pem',p/'key.pem')
    with ThreadingHTTPServer(('127.0.0.1',0),Relay) as relay:
        relay.socket=tls.wrap_socket(relay.socket,server_side=True)
        threading.Thread(target=relay.serve_forever,daemon=True).start()
        try:
            compose('up','-d','--wait')
            tenant,admin,other,bid,badmin=json.loads(probe("""
root=os.environ['DE_BOOTSTRAP_TOKEN']
a,b=[call(root,'createTenant',name=n,adminName='Admin') for n in ('Alpha','Beta')]
c=call(root,'createTenant',name='Gamma',adminName='Admin')
print(json.dumps([a['id'],a['token'],c['token'],b['id'],b['token']]))
"""))
            url='https://host.docker.internal:'+str(relay.server_port)+'/v1'
            env.update(DE_MODEL_REMOTE_TENANT=tenant,DE_MODEL_REMOTE_NAME='qwen2.5:1.5b',DE_MODEL_REMOTE_URL=url,DE_ALLOW_EXTERNAL_MODEL=url,DE_REMOTE_SECRET_PATH=(p/'secret').as_posix())
            ca=p/'qa.yaml';ca.write_text('services:\n  worker1: &testca\n    environment:\n      SSL_CERT_FILE: /qa.pem\n    volumes: ["'+(p/'cert.pem').as_posix()+':/qa.pem:ro"]\n  worker2: *testca\n')
            cmd.extend(['-f','deploy/enterprise16/remote16.yaml','-f',str(ca)])
            compose('up','-d','--wait')
            def mounts(worker,expected):
                source="from pathlib import Path;d=Path('/run/secrets');print(sorted(x.name for x in d.iterdir()) if d.exists() else [])"
                assert compose('exec','-T',worker,'python3','-c',source)==str(expected)
            mounts('worker1',['remote_key']);mounts('worker2',[]);mounts('server',[])
            (p/'secret2').write_text(second)
            url2=url.replace('/v1','/beta/v1')
            env.update(DE_MODEL_REMOTE_TENANT_2=bid,DE_MODEL_REMOTE_NAME_2='qwen2.5:1.5b',DE_MODEL_REMOTE_URL_2=url2,DE_ALLOW_EXTERNAL_MODEL_2=url2,DE_REMOTE_SECRET_PATH_2=(p/'secret2').as_posix())
            (p/'alternate').write_text(alternate)
            env['DE_STANDBY_SECRET_PATH']=(p/'alternate').as_posix()
            cmd.extend(['-f','deploy/enterprise16/remote-pair16.yaml','-f','deploy/enterprise16/standby1.yaml'])
            compose('up','-d','--wait')
            mounts('worker1',['remote_key','standby1']);mounts('worker2',['remote_key_2']);mounts('server',[])
            auth='a,b,z='+repr((admin,other,badmin))+'\n'
            bm,be=json.loads(probe(auth+"""
d=call(z,'createDepartment',name='Dept')['id'];m=call(z,'createMember',department=d,name='Boss')['token']
owner=call(m,'me')['member'];name='openai/qwen2.5:1.5b'
e=call(z,'onboard',name='TestEmployee',owner=owner,role='Staff',modelName=name,limit=3)['id']
for model in (name,'qwen2.5:1.5b'):
    assert call(z,'onboard',name='Overflow',owner=owner,role='Staff',modelName=model,limit=3)==400
assert [r['id'] for r in call(z,'state')['employees']]==[e]
print(json.dumps([m,e]))
"""))
            print('PASS dedicated mounts, second tenant first, no overflow',be)
            m=json.loads(probe(auth+"""
name='openai/qwen2.5:1.5b'
assert call(a,'state')['remoteModels']==[name] and not call(b,'state')['remoteModels']
assert call(b,'onboard',modelName=name,owner='owner',name='Denied',role='Role',limit=3)==400
d=call(a,'createDepartment',name='Dept')['id'];m=call(a,'createMember',department=d,name='Boss')['token']
print(json.dumps(m))
"""))
            address=compose('port','server','8080');assert address.startswith('127.0.0.1:')
            with sync_playwright() as pw:
                browser=pw.chromium.launch(channel='chrome',headless=True)
                try:
                    page=browser.new_page();page.set_default_timeout(13000)
                    for token in (other,admin):
                        page.goto('http://'+address)
                        page.get_by_label('管理凭证').fill(token)
                        with page.expect_response('**/api/state') as result:page.get_by_role('button',name='登录').click()
                        assert result.value.ok
                        select=page.get_by_label('授权模型');select.locator('option').first.wait_for(state='attached')
                        assert ('openai/' in select.inner_text())==(token==admin)
                    select.select_option('openai/qwen2.5:1.5b')
                    page.get_by_label('员工姓名').fill('TestEmployee');page.get_by_label('岗位',exact=True).fill('Staff')
                    page.get_by_label('模型调用上限').fill('3')
                    page.get_by_text('工作档案与记忆',exact=True).click()
                    page.locator('[name=memory]').fill('PRIVATE-PROFILE')
                    with page.expect_response('**/api/onboard') as receipt:page.get_by_role('button',name='确认入职').click()
                    assert receipt.value.ok
                    e=receipt.value.json()['id']
                    page.get_by_text('外部 · openai/qwen2.5:1.5b',exact=True).wait_for()
                    print('PASS Chrome scoped selection and onboarding',e,flush=True)
                finally:browser.close()
            compose('stop','server')
            out=probe('m,e='+repr((m,e))+'\n'+"""
for i,text in enumerate(('EARLIER','在线：Say hello in Chinese.')):
    mid=call(m,'send',employee=e,text=text)['id']
    for _ in range(70):
        replies=[r for r in call(m,'history',employee=e)['rows'] if r.get('quote')==mid and r['author']==e]
        if replies:break
        time.sleep(1)
    assert replies
    if not i:assert '在线：' in replies[0]['body']
    else:print(json.dumps([mid,replies[0]['body']]))
""",'worker1')
            mid,text=json.loads(out);assert len(calls)==1 and text==calls[0]['choices'][0]['message']['content'].strip(),(len(calls),text[:70])
            print('PASS TLS private reply',mid,calls[0]['usage'],flush=True)
            out=probe('m,e='+repr((bm,be))+'\n'+"""
mid=call(m,'send',employee=e,text='在线：Say hello to Beta.')['id']
for _ in range(70):
    replies=[r for r in call(m,'history',employee=e)['rows'] if r.get('quote')==mid and r['author']==e]
    if replies:break
    time.sleep(1)
assert replies
print(json.dumps([mid,replies[0]['body']]))
""",'worker2')
            mid,text=json.loads(out);assert len(calls)==2 and text==calls[1]['choices'][0]['message']['content'].strip()
            print('PASS distinct TLS destination and bearer',mid,calls[1]['usage'])
            compose('up','-d','--wait');compose('restart','worker1','worker2');compose('up','-d','--wait')
            sibling=json.loads(probe(auth+'e,be='+repr((e,be))+'\n'+"""
assert call(a,'inspect',id=be)==call(z,'inspect',id=e)==404
print(json.dumps(call(z,'inspect',id=be)['tokens']))
"""))
            usage=calls[1]['usage'];assert sibling==dict(input=usage['prompt_tokens'],output=usage['completion_tokens'],missing=0)
            state=json.loads(probe(auth+'e='+repr(e)+'\n'+"""
s=call(a,'inspect',id=e);assert s['used']==1 and s['provider']=='openai'
assert call(b,'inspect',id=e)==404
assert call(a,'rotateKey',id=e,revision=0)==403
assert call(z,'rotateKey',id=e,revision=0)==404
assert call(a,'revokeModel',id=e)['status']=='paused'
assert call(a,'resume',id=e)==403
print(json.dumps(s['tokens']))
"""))
            u=calls[0]['usage'];assert state==dict(input=u['prompt_tokens'],output=u['completion_tokens'],missing=0)
            print('PASS scope, restart, receipt, revoke',state)
            with sync_playwright() as pw:
                browser=pw.chromium.launch(channel='chrome',headless=True)
                try:
                    page=browser.new_page();page.set_default_timeout(15000)
                    page.goto('http://'+compose('port','server','8080'))
                    page.get_by_label('管理凭证').fill(admin)
                    def click(label):page.get_by_role('button',name=label,exact=True).click()
                    click('登录');page.once('dialog',lambda dialog:dialog.accept())
                    with page.expect_response('**/api/rotateKey') as switch:click('切换模型密钥')
                    assert switch.value.ok and switch.value.json()['keyRevision']==1
                    page.get_by_text('已切换至密钥 B，版本 1，仍暂停。',exact=True).wait_for()
                    assert len(calls)==2
                    compose('restart','worker1');compose('up','-d','--wait')
                    probe(auth+'e='+repr(e)+'\n'+"""
s=call(a,'inspect',id=e);assert s['status']=='paused' and s['keyRevision']==1 and s['used']==1
assert call(a,'rotateKey',id=e,revision=0)==400
assert call(a,'resume',id=e)==403
""")
                    click('重新授权模型');click('恢复');page.get_by_role('button',name='暂停',exact=True).wait_for()
                finally:browser.close()
            result=probe(auth+'m,e,be='+repr((m,e,be))+'\n'+"""
mid=call(m,'send',employee=e,text='在线：Say hello in Chinese.')['id']
for _ in range(70):
    replies=[r for r in call(m,'history',employee=e)['rows'] if r.get('quote')==mid and r['author']==e]
    if replies:break
    time.sleep(1)
assert replies and call(a,'inspect',id=e)['used']==2
s=call(z,'inspect',id=be);assert s['keyRevision']==0 and s['used']==1 and not s['standby']
print(json.dumps([mid,replies[0]['body']]))
""")
            mid,text=json.loads(result);assert len(calls)==3 and text==calls[-1]['choices'][0]['message']['content'].strip()
            print('PASS Chrome A->B, paused restart, stale refusal, fresh bearer, sibling unchanged',mid)
        finally:
            relay.shutdown();compose('down','-v')
            for args in (['ps','-aq'],['volume','ls','-q'],['network','ls','-q']):
                assert not subprocess.check_output(['docker',*args,'--filter','label=com.docker.compose.project='+project]).strip()
            print('cleanup verified',project)
