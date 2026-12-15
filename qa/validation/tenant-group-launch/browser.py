"""Only the operator session grant is delivered to this isolated browser; never a device token."""
from urllib.parse import urlsplit
import hashlib,json,os,re,socket,sys
from playwright.sync_api import sync_playwright,expect

def need(v,c):
    if not v:raise ValueError(c)

def main(out):
    need(os.getresuid()==(61132,)*3 and not os.getgroups() and {n for _,n in socket.if_nameindex()}=={'lo'} and not any(os.path.exists(p) for p in ('/root','/mnt','/etc/weyai-de/tenant-runtime')),'BROWSER_SCOPE')
    f=json.load(sys.stdin);pins=f.pop('asset_pins',None);need(set(f)=={'origin','grant','org','emp','revision','digest','groups'} and (pins is None or set(pins)=={'/','/app.js','/app.css'}),'FRAME');origin=f['origin'].rstrip('/');need(re.fullmatch(r'http://127\.0\.0\.1:[1-9][0-9]{0,4}',origin),'ORIGIN');route=f"/api/tenants/{f['org']}/employees/{f['emp']}";posts=[];denied=[];rows=[]
    with sync_playwright() as pw:
        out['stage']='launch';browser=pw.chromium.launch(executable_path='/opt/google/chrome/chrome',headless=True,chromium_sandbox=True,timeout=15000,args=['--disable-background-networking','--disable-component-update','--disable-breakpad','--disable-crash-reporter','--no-proxy-server','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1'])
        try:
            ctx=browser.new_context(service_workers='block');ctx.set_default_timeout(9000);page=ctx.new_page();page.goto('chrome://sandbox');expect(page.get_by_text('You are adequately sandboxed.',exact=True)).to_be_visible(timeout=5000)
            def guard(r):
                req=r.request;url=urlsplit(req.url)
                if not req.url.startswith(origin+'/') or (req.method=='POST' and url.path not in ('/api/session',route+'/group-check')):denied.append(True);r.abort();return
                if req.method=='POST':posts.append(url.path)
                r.continue_()
            ctx.route('**/*',guard);ctx.route_web_socket('**/*',lambda r:(denied.append(True),r.close()));
            assets={}
            if pins is not None:
                def collect(response):
                    path=urlsplit(response.url).path
                    if path in pins and response.url==origin+path and response.status==200:assets[path]=response
                page.on('response',collect)
            out['stage']='session';page.goto(origin+'/#'+f.pop('grant'));expect(page.locator('#actor')).to_have_text('local-operator');need(not urlsplit(page.url).fragment,'GRANT_NOT_REMOVED')
            roster=page.locator('#roster button').filter(has_text=f['emp']);roster.click();expect(page.locator('#groupConfigPhase')).to_contain_text('本版工作群配置已核实安装')
            if pins is not None:
                actual={k:hashlib.sha256(v.body()).hexdigest() for k,v in assets.items()};need(actual==pins,'PACKAGE_ASSET_HASH');out['served_sha256']=actual
            for group,state in zip(f['groups'],['confirmed','unconfirmed']):
                out['stage']=state;btn=page.locator(f'#groupStatusList button[data-group="{group}"]');row=btn.locator('..');expect(btn).to_be_enabled();expect(row).not_to_contain_text('本次核实在群')
                with page.expect_response(lambda r:r.request.method=='POST' and r.url==origin+route+'/group-check') as waiting:btn.click()
                resp=waiting.value;ask=dict(group=group,digest=f['digest'],revision=f['revision']);need(resp.status==200 and resp.request.post_data_json==ask and resp.json()==ask|dict(membership=state),'RESPONSE_BINDING');expect(row).to_contain_text('本次核实在群' if state=='confirmed' else '本次未核实');expect(row).to_contain_text('群内工作未验证');rows.append(dict(group=group,state=state,revision=f['revision'],digest=f['digest']))
            out['stage']='refresh';page.reload();roster.click();expect(page.locator('#groupStatusList button')).to_have_count(2);expect(page.locator('#groupStatusList')).not_to_contain_text('本次核实在群');expect(page.locator('#imChat')).to_be_hidden();need(posts==['/api/session',route+'/group-check',route+'/group-check'] and not denied,'BROWSER_WIRE');out.update(stage='done',rows=rows,posts=posts,reload_cleared=True,no_egress=True,sandbox=True);ctx.close()
        finally:browser.close()
if __name__=='__main__':
    out={'stage':'private_scope'};rc=0
    try:main(out)
    except Exception as e:out['error']=str(e) if re.fullmatch('[A-Z_]{3,60}',str(e)) else type(e).__name__;rc=2
    print(json.dumps(out));sys.exit(rc)
