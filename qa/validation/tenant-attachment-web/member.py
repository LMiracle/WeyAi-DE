from pathlib import Path
from urllib.parse import urlsplit
from hashlib import sha256
import sys,json,os,time,re
from playwright.sync_api import sync_playwright,expect

def need(v,code):
    if not v:raise ValueError(code)
def tell(name,o):print(json.dumps({'event':name,'data':o},ensure_ascii=True),flush=True)
def main():
    need(os.getuid()==61132 and not Path('/mnt').exists(),'FS_SCOPE');f=json.loads(sys.stdin.readline());origin='http://127.0.0.1:'+str(f['port']);token=f['member'];root=f['room'];wire=[];renders=[];observed=set();bad=[];assets=f['assets'];key=f['key'];file_path='/uploads/'+key;stage='launch'
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path='/opt/google/chrome/chrome',headless=True,chromium_sandbox=True,args=['--disable-background-networking','--disable-component-update','--disable-breakpad','--disable-crash-reporter','--no-proxy-server','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1']);ctx=browser.new_context(locale='en-US',viewport={'width':1496,'height':1000},service_workers='block',accept_downloads=True);ctx.set_default_timeout(10000)
            try:
                stage='origin';sandbox=ctx.new_page();sandbox.goto('chrome://sandbox');expect(sandbox.get_by_text('You are adequately sandboxed.',exact=True)).to_be_visible();sandbox.close()
                def route(r):
                    if r.request.url.startswith(origin+'/') and token not in r.request.url:return r.continue_()
                    bad.append('blocked');return r.abort()
                ctx.route('**/*',route);ctx.route_web_socket('**/*',lambda r:r.connect_to_server() if r.url.split('?')[0]=='ws://127.0.0.1:'+str(f['port'])+'/ws' else r.close());ctx.add_init_script('if(location.origin==='+json.dumps(origin)+'&&!localStorage.getItem("cumora.auth.token")){localStorage.setItem("cumora.auth.token",'+json.dumps(token)+');localStorage.setItem("cumora.auth.company","A")}');page=ctx.new_page()
                def on_response(res):
                    path=urlsplit(res.url).path
                    if path==file_path:
                        req=res.request;wire.append({'method':req.method,'http':res.status,'bound':req.headers.get('authorization')=='Bearer '+token and req.headers.get('x-company-id')=='A','no_query':not urlsplit(res.url).query})
                    elif path=='/api/conversations/'+root+'/messages' and res.ok and res.request.method=='GET':
                        if any(z.get('id')==f['message'] and any(t.get('key')==key for t in (z.get('attachments') or [])) for z in res.json()):renders.append('history-'+str(len(renders)))
                    elif path in assets and res.ok:
                        if sha256(res.body()).hexdigest()==assets[path]:observed.add(path)
                page.on('response',on_response)
                with page.expect_response(lambda r:r.url==origin+'/api/auth/me' and r.ok) as ident:page.goto(origin,wait_until='domcontentloaded')
                me=ident.value.json();need(me['user']['id']=='A-peer' and {(r['id'],r['role']) for r in me['companies']}=={('A','member'),('B','member')},'SCOPE');stage='open_room'
                row=page.locator('div.cursor-pointer.grid').filter(has=page.get_by_text('G01 synthetic group',exact=True));card=page.get_by_role('region',name='聊天附件：report.csv',exact=True);preview=page.get_by_role('region',name='附件预览',exact=True)
                def open_room():
                    nonlocal stage
                    stage='room_row';row.click();stage='attachment_card';expect(card).to_be_visible();need(any(x.startswith('history-') for x in renders),'NATIVE_HISTORY')
                def open_preview():
                    with page.expect_response(lambda r:r.url==origin+file_path and r.request.method=='GET' and r.ok):card.get_by_role('button',name='预览附件',exact=True).click()
                    expect(preview.locator('pre')).to_have_text(f['text'].strip());need(not page.locator('[href^="/uploads/attachments/"], [src^="/uploads/attachments/"]').count(),'RAW_PATH');need(token not in page.locator('body').inner_html(),'DOM_AUTH')
                def switch(src,dst):
                    page.get_by_role('button',name=re.compile('Test '+src+'.*▾')).click();page.get_by_role('button',name=re.compile('Test '+dst+'.*member')).click();expect(page.get_by_role('button',name=re.compile('Test '+dst+'.*▾'))).to_be_visible();expect(preview).to_have_count(0);expect(page.get_by_text(f['text'].strip(),exact=True)).to_have_count(0)
                open_room();stage='preview_save';open_preview();renders.append('initial');
                with page.expect_download() as dl:card.get_by_role('button',name='保存附件',exact=True).click()
                obj=dl.value;dest=Path('/tmp/member-export.csv');obj.save_as(dest);need(obj.suggested_filename=='report.csv' and sha256(dest.read_bytes()).hexdigest()==f['sha256'],'SAVED_DISK');dest.unlink();need(not dest.exists(),'DOWNLOAD_CLEANUP');open_preview();stage='company_switch';switch('A','B');renders.append('b_has_no_a_preview');switch('B','A');open_room();open_preview();renders.append('fresh_a');need(all(x['bound'] and x['no_query'] for x in wire),'REQUEST_SCOPE');tell('ready_to_remove',dict(saved_sha256=f['sha256'],filename=obj.suggested_filename,renders=renders));need(sys.stdin.readline().strip()=='removed','NO_REMOVAL_ACK');stage='after_removal'
                expect(preview).to_have_count(0,timeout=14500);expect(card.get_by_role('status')).to_have_text('附件不可用或访问权限已变更');expect(page.get_by_text(f['text'].strip(),exact=True)).to_have_count(0);prior_downloads=[];page.on('download',lambda d:prior_downloads.append(1));
                with page.expect_response(lambda r:r.url==origin+file_path and r.request.method=='GET' and r.status==404):card.get_by_role('button',name='保存附件',exact=True).click()
                expect(card.get_by_role('status')).to_have_text('附件不可用或访问权限已变更');need(not prior_downloads and all(x['bound'] and x['no_query'] for x in wire) and any(x['method']=='HEAD' and x['http']==404 for x in wire),'NATIVE_DENIAL');need('/' in observed and any(x.endswith('.js') for x in observed),'CANDIDATE_JS');tell('verified',dict(wire=wire,assets=sorted(observed),denied_downloads=0,preview_removed=True,unexpected_network=len(bad),url_session_free=True))
            finally:ctx.close();browser.close()
    except Exception as exc:tell('failed',dict(stage=stage,reason=type(exc).__name__));raise SystemExit(2)
if __name__=='__main__':main()
