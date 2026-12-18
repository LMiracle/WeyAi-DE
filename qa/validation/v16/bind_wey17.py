"""Test only a disposable local server and random passwords."""
import os,sys,secrets,tempfile,threading
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
sys.path.insert(0,str(Path(__file__).resolve().parents[3]/'de-server/tenant'))
from console16 import serve
from login16 import install
os.environ.update(DE_IM_URL='im',DE_SLOTS='a,b',DE_DSH16='1')
with tempfile.TemporaryDirectory() as d,sync_playwright() as pw:
    root=Path(d);old=secrets.token_hex(32);pwd=secrets.token_hex(16);new=secrets.token_hex(16)
    srv=serve(('127.0.0.1',0),root,old,lambda _:None,password_login=True)
    install(root,pwd)
    threading.Thread(target=srv.serve_forever,daemon=True).start()
    url='http://127.0.0.1:'+str(srv.server_port)
    browser=pw.chromium.launch(channel='chrome');p=browser.new_page();p.set_default_timeout(30000);p.goto(url)
    p.evaluate("() => {window.prompt=window.confirm=()=>{throw Error('prompt() is not supported.')} }")
    p.fill('#auth [name=username]','admin');p.fill('#auth [name=password]',pwd)
    with p.expect_response('**/api/login') as res:p.click('#auth button')
    headers={'Authorization':'Bearer '+res.value.json()['session']}
    def api(op,**kw):
        r=p.request.post(url+'/api/'+op,data=kw,headers=headers);assert r.ok;return r.json()
    t=api('createTenant',name='QA')['id'];dep=api('createDepartment',tenantId=t,name='Ops')['id']
    for name in ['Alice','Bob']:api('createMember',tenantId=t,name=name,department=dep)
    p.click('#refresh');p.select_option('#tenantPicker',t)
    buttons=p.locator('#members button').filter(has_text='绑定 WeyAi');buttons.first.click()
    assert 'prompt()' not in p.locator('#error').inner_text(),'native prompt still invoked'
    def members():return api('state',tenantId=t)['members']
    p.fill('#weyOrg','200');p.fill('#weyUser','42');p.click('#weyCancel');assert not members()[0].get('weyUser')
    def submit():
        with p.expect_response('**/api/bindWey') as r:p.click('#weySave')
        return r.value.status
    buttons.first.click();p.fill('#weyOrg','200');p.fill('#weyUser','42');assert submit()==200
    expect(p.locator('#weyDialog')).not_to_be_visible();assert members()[0]['weyUser']=='42'
    buttons.first.click();p.fill('#weyOrg','200');p.fill('#weyUser','42');assert submit()==400
    expect(p.locator('#weyError')).to_contain_text('已绑定');p.click('#weyCancel')
    p.locator('#members button').filter(has_text='200 / 42').click();assert p.input_value('#weyUser')=='42'
    p.click('#weyRemove');assert members()[0]['weyUser']=='42';assert submit()==200
    expect(p.locator('#weyDialog')).not_to_be_visible();assert not members()[0].get('weyUser')
    expect(buttons).to_have_count(2);expect(p.locator('#refresh')).to_be_enabled()
    print('PASS cancel/bind/readback/conflict/reopen/unbind with prompt and confirm blocked')
    browser.close();srv.shutdown();srv.server_close()
