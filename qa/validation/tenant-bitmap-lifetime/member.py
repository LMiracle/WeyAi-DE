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
                ctx.route('**/*',route);ctx.route_web_socket('**/*',lambda r:r.connect_to_server() if r.url.split('?')[0]=='ws://127.0.0.1:'+str(f['port'])+'/ws' else r.close());ctx.add_init_script('if(location.origin==='+json.dumps(origin)+'&&!localStorage.getItem("cumora.auth.token")){localStorage.setItem("cumora.auth.token",'+json.dumps(token)+');localStorage.setItem("cumora.auth.company","A")}');ctx.add_init_script(f['hook'].replace('__FIXTURE_PATH__',json.dumps(file_path)));page=ctx.new_page();downloads=[];page.on('download',lambda d:downloads.append(d.suggested_filename))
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
                me=ident.value.json();need(me['user']['id']=='A-peer' and {(r['id'],r['role']) for r in me['companies']}=={('A','member'),('B','member')},'SCOPE');stage='room'
                row=page.locator('div.cursor-pointer.grid').filter(has=page.get_by_text('G01 synthetic group',exact=True));card=page.get_by_role('region',name='聊天附件：scope.png',exact=True);preview=page.get_by_role('region',name='附件预览',exact=True);img=preview.get_by_role('img',name='scope.png');bar=page.locator('header');released=[]
                def enter():row.click();expect(card).to_be_visible();need(any(x.startswith('history-') for x in renders),'HISTORY')
                def change(src,dst):
                    bar.get_by_role('button',name=re.compile('Test '+src+'.*▾')).click();bar.get_by_role('button',name=re.compile('Test '+dst+'.*member')).click();expect(bar.get_by_role('button',name=re.compile('Test '+dst+'.*▾'))).to_be_visible();expect(preview).to_have_count(0)
                def painted():page.evaluate('()=>new Promise(ok=>requestAnimationFrame(()=>requestAnimationFrame(ok)))')
                def count():return page.evaluate('()=>__bitmapQA.urls.length')
                enter();stage='held_result'
                for action,button in [('preview','预览附件'),('save','保存附件')]:
                    page.evaluate('id=>__bitmapQA.arm(id)',action);card.get_by_role('button',name=button,exact=True).click();page.wait_for_function("id=>__bitmapQA.events.some(x=>x.id===id&&x.step==='held')",arg=action);need(count()==0 and not downloads,'EARLY_EFFECT');change('A','B');page.evaluate('id=>__bitmapQA.release(id)',action);page.wait_for_function("id=>__bitmapQA.events.some(x=>x.id===id&&x.step==='returned')",arg=action);painted();expect(preview).to_have_count(0);need(count()==0 and not downloads,'STALE_RESULT');expect(page.locator('img[src^="blob:"]')).to_have_count(0);events=page.evaluate('id=>__bitmapQA.events.filter(e=>e.id===id)',action);need([(x['step'],x['org']) for x in events]==[('held','A'),('release','B'),('returned','B')] and events[0]['status']==200 and events[0]['digest']==f['sha256'],'BARRIER');released.append(dict(action=action,events=events,blob_allocations=count(),downloads=len(downloads)));change('B','A');enter()
                tell('late_checked',dict(cases=released));stage='image_lifetime';clean=[]
                def bitmap():
                    card.get_by_role('button',name='预览附件',exact=True).click();expect(img).to_be_visible();r=img.evaluate("async el=>{await el.decode();const c=document.createElement('canvas');c.width=el.naturalWidth;c.height=el.naturalHeight;const ctx=c.getContext('2d');ctx.drawImage(el,0,0);return {size:[c.width,c.height],pixels:[...ctx.getImageData(0,0,c.width,c.height).data],id:__bitmapQA.urls.findIndex(x=>x.url===el.src)}}");need(r['size']==[2,1] and r['pixels']==f['pixels'] and r['id']==len(clean),'BITMAP_PIXELS');return r
                def check_closed(action,snapshot):
                    expect(preview).to_have_count(0);q=page.evaluate('async i=>{const v=__bitmapQA.urls[i],el=new Image();el.src=v.url;let readable=false;try{await el.decode();readable=true}catch{}return {type:v.type,origin:v.createOrg,count:v.revokes,readable}}',snapshot['id']);need(q==dict(type='image/png',origin='A',count=1,readable=False),'BLOB_NOT_REVOKED');clean.append(dict(action=action,size=snapshot['size'],pixels=snapshot['pixels'],url_index=snapshot['id'],revokes=q['count'],readable_after=q['readable']))
                r=bitmap();card.get_by_role('button',name='关闭预览',exact=True).click();check_closed('close',r);r=bitmap();change('A','B');check_closed('switch',r);change('B','A');enter();r=bitmap();tell('ready_to_remove',dict(clean=clean,decoded_before_removal=r));need(sys.stdin.readline().strip()=='removed','REMOVAL_ACK');stage='server_revoke';expect(preview).to_have_count(0,timeout=14500);check_closed('remove',r);expect(card.get_by_role('status')).to_have_text('附件不可用或访问权限已变更');need(all(t['bound'] and t['no_query'] for t in wire) and any(t['method']=='HEAD' and t['http']==404 for t in wire),'NATIVE_DENIAL');need(count()==len(clean) and not downloads and '/' in observed and any(t.endswith('.js') for t in observed) and not bad,'FINAL_STATE');tell('verified',dict(clean=clean,downloads=0,wire=wire,assets=sorted(observed),unexpected_network=len(bad),live_urls=page.evaluate('()=>__bitmapQA.urls.filter(x=>!x.revokes).length')))
            finally:ctx.close();browser.close()
    except Exception as exc:tell('failed',dict(stage=stage,reason=(str(exc) if isinstance(exc,ValueError) and re.fullmatch('[A-Z_]{1,40}',str(exc)) else type(exc).__name__)));raise SystemExit(2)
if __name__=='__main__':main()