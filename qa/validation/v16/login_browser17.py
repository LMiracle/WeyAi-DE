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
    def state(key):return p.request.post(url+'/api/state',data={},headers={'Authorization':'Bearer '+key}).status
    assert state(old)==403
    def login(password):
        p.fill('#auth [name=username]','admin');p.fill('#auth [name=password]',password)
        with p.expect_response('**/api/login') as res:p.click('#auth button')
        return res.value
    assert login('wrong').status==403
    key=login(pwd).json()['session'];expect(p.locator('#workspace')).to_be_visible();assert state(key)==200
    p.click('#change');p.fill('#passwordForm [name=current]',pwd);p.fill('#passwordForm [name=password]',new);p.fill('#repeat',new)
    with p.expect_response('**/api/changePassword') as changed:p.click('#passwordForm button[type=submit]')
    assert changed.value.ok
    p.wait_for_selector('#auth',state='visible');assert state(key)==403 and login(pwd).status==403
    key=login(new).json()['session'];p.click('#out');p.wait_for_selector('#auth',state='visible');assert state(key)==403
    browser.close();srv.shutdown();srv.server_close()
    print('PASS old credential denied, incorrect password, login, change, revocation, logout')
