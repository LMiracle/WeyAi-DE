from playwright.sync_api import sync_playwright,expect
from urllib.parse import urlsplit
import hashlib,json,os,sys

def main():
    f=json.load(sys.stdin);origin=f['origin'].rstrip('/');assert urlsplit(origin).hostname=='127.0.0.1' and os.getuid()==61132 and not os.path.exists('/mnt');stage='launch';posts=[];assets={};outside=[]
    try:
        with sync_playwright() as pw:
            b=pw.chromium.launch(executable_path='/opt/google/chrome/chrome',headless=True,chromium_sandbox=True,args=['--disable-background-networking','--disable-component-update','--disable-breakpad','--disable-crash-reporter','--no-proxy-server','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1']);ctx=b.new_context(viewport={'width':1400,'height':950},service_workers='block');ctx.set_default_timeout(10000)
            try:
                route=f"/api/tenants/{f['org']}/employees/{f['emp']}/handoff/check"
                def guard(r):
                    q=r.request;path=urlsplit(q.url).path
                    if not q.url.startswith(origin+'/') or (q.method=='POST' and path not in ('/api/session',route)):outside.append(True);r.abort();return
                    if q.method=='POST':posts.append(path)
                    r.continue_()
                ctx.route('**/*',guard);page=ctx.new_page();page.goto('chrome://sandbox');expect(page.get_by_text('You are adequately sandboxed.',exact=True)).to_be_visible();
                def capture(r):
                    key=urlsplit(r.url).path
                    if key in f['pins'] and r.ok:assets[key]=hashlib.sha256(r.body()).hexdigest()
                page.on('response',capture);stage='session';page.goto(origin+'/#'+f['grant']);expect(page.locator('#actor')).to_have_text('local-operator');stage='employee';page.locator('#roster button').filter(has_text=f['emp']).click();page.get_by_role('link',name='管理换机').click();row=page.locator('#history article').filter(has_text=f['id']);expect(row).to_be_visible();expect(row).to_contain_text('当前分配：本页尚未核对');stage='check';
                with page.expect_response(lambda r:r.url==origin+route and r.request.method=='POST') as pending:row.get_by_role('button',name='只读核对').click()
                resp=pending.value;v=resp.json();assert resp.status==200 and v['id']==f['id'] and resp.request.post_data_json=={'id':f['id']} and v['observation']==f['phase'];fragment='确认已登记，尚未签发新租约' if f['phase']=='before_issue' else '新租约已签发，尚未登记派发';expect(row).to_contain_text(fragment);expect(row).not_to_contain_text('员工当前在目标设备');stage='reload';page.reload();expect(row).to_contain_text('当前分配：本页尚未核对');expect(row).not_to_contain_text(fragment);assert posts==['/api/session',route] and not outside;stage='assets';actual=dict(assets);assert actual==f['pins'];print(json.dumps(dict(status='PASS',id=f['id'],phase=v['observation'],state=v['state'],message=fragment,scope_cleared_on_reload=True,posts=posts,assets=actual,outside=0)))
            finally:ctx.close();b.close()
    except Exception as exc:print(json.dumps(dict(status='FAIL',stage=stage,kind=type(exc).__name__)));sys.exit(2)
if __name__=='__main__':main()
