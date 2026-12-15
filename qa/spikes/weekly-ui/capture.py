"""One real Chrome and one member session (stdin), no persistence outside private tmpfs."""
from pathlib import Path as P
from urllib.parse import urlsplit
import hashlib,json,sys,re,os,collections
from playwright.sync_api import sync_playwright,expect
from PIL import Image,ImageStat
stage='inputs';p=None;ctx=None;proc=None
try:
    a=json.load(sys.stdin);o=a['url'];assert re.fullmatch(r'http://127\.0\.0\.1:[0-9]+',o);who=a['role'];assert who in ('requester','manager');principal='A-'+who;dm=a['dm'];assert re.fullmatch('[a-zA-Z0-9_-]+',dm);token=a.pop('session');assert token
    dest=P(a['dest']);assert dest.is_dir(); stage='launch';seen={};static_missing=[];page_errors=[];blocked=collections.Counter();history=None;me=None
    with sync_playwright() as pw:
        proc=pw.chromium.launch(executable_path='/opt/google/chrome/chrome',chromium_sandbox=True,timeout=15000,args=['--disable-background-networking','--disable-component-update']);ctx=proc.new_context(viewport={'width':1496,'height':1100},device_scale_factor=1,locale='zh-CN',timezone_id='Asia/Shanghai',service_workers='block');ctx.set_default_timeout(11000)
        def guard(route):
            parsed=urlsplit(route.request.url)
            if parsed.scheme in ('http','https') and parsed.scheme+'://'+parsed.netloc==o:return route.continue_()
            blocked[parsed.hostname or '(none)']+=1;return route.abort()
        ctx.route('**/*',guard);p=ctx.new_page();p.on('pageerror',lambda exc:page_errors.append(type(exc).__name__))
        def note(response):
            global history,me
            u=urlsplit(response.url)
            if u.scheme+'://'+u.netloc!=o:return
            if u.path=='/api/auth/me' and response.ok:me=response.json()
            if u.path=='/api/conversations/'+dm+'/messages' and response.request.method=='GET' and response.ok:history=response.json()
            if u.path.startswith('/assets/') and response.ok:seen[u.path.lstrip('/')]=hashlib.sha256(response.body()).hexdigest()
            if u.path.endswith('.png') and not response.ok:static_missing.append(response.status)
        p.on('response',note)
        # Pre-provisioned test member, same as an already signed-in profile; no OAuth, no combined payload.
        stage='open';ctx.add_init_script('if(location.origin==='+json.dumps(o)+'){localStorage.setItem("cumora.auth.token",'+json.dumps(token)+');localStorage.setItem("cumora.auth.company","A");}')
        p.goto(o,wait_until='domcontentloaded');stage='dm_click';target=p.locator('div.cursor-pointer.grid').filter(has=p.get_by_text('Agent A-sales',exact=True));expect(target).to_have_count(1);target.click();stage='rows';rows=p.locator('[data-msg-id]');expect(rows).to_have_count(4 if who=='requester' else 2);p.wait_for_function('document.fonts.status === "loaded"');assert me['user']['id']==principal and any(c['id']=='A' and c['role']=='member' for c in me['companies']);assert isinstance(history,list)
        ids=rows.evaluate_all("r=>r.map(x=>x.dataset.msgId)");assert ids==[r['id'] for r in history]; own={r['id']:r for r in history}; stage='compare';records=[];jumps=[]
        for j,(key,r) in enumerate(zip(ids,history)):
            assert r['conversationId']==dm;body=r['body'];quote=r.get('quotedMessageId');loc=rows.nth(j);expect(loc).to_be_visible();expect(loc.get_by_text(body,exact=True)).to_be_visible();
            if quote:
                assert r['quoted']['id']==quote and r['quoted']['body']==own[quote]['body'];link=loc.locator('button[title]').filter(has_text=own[quote]['body']);expect(link).to_have_count(1);link.click();expect(p.locator('[id="m-'+quote+'"].quote-jump-flash')).to_be_visible(timeout=2000);jumps.append({'from':key,'target':quote,'flashObserved':True})
            rect=loc.bounding_box();assert rect and rect['x']>=0 and rect['y']>=0 and rect['x']+rect['width']<=1497 and rect['y']+rect['height']<=1101;records.append({'id':key,'author':r['authorId'],'textSha256':hashlib.sha256(body.encode()).hexdigest(),'quote':quote,'rect':rect})
        assert len(jumps)==(2 if who=='requester' else 1);assert who!='requester' or 'SYNTH-A-MANAGER-ONLY' not in p.locator('body').inner_text();stage='mouse';p.mouse.move(10,8);stage='flash_end';expect(p.locator('.quote-jump-flash')).to_have_count(0);stage='paint';p.evaluate('() => new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))');stage='framing'
        # Test the painted text (not just virtuous list wrappers) against its scroll clip and hit-test.
        probe="""el=>{const rg=document.createRange();rg.selectNodeContents(el);let rects=[...rg.getClientRects()].filter(r=>r.width>1&&r.height>1);let clip={l:0,t:0,r:innerWidth,b:innerHeight};for(let e=el;e;e=e.parentElement){const g=getComputedStyle(e),r=e.getBoundingClientRect();if(+g.opacity<.99||g.visibility==='hidden')return false;if(/auto|scroll|hidden|clip/.test(g.overflowY)){clip.t=Math.max(clip.t,r.top);clip.b=Math.min(clip.b,r.bottom)}if(/auto|scroll|hidden|clip/.test(g.overflowX)){clip.l=Math.max(clip.l,r.left);clip.r=Math.min(clip.r,r.right)}}return rects.length>0&&rects.every(r=>r.top>=clip.t-1&&r.bottom<=clip.b+1&&r.left>=clip.l-1&&r.right<=clip.r+1&&el.contains(document.elementFromPoint((r.left+r.right)/2,(r.top+r.bottom)/2)))}"""
        for i,r in enumerate(history):
            parent=rows.nth(i); assert parent.get_by_text(r['body'],exact=True).evaluate(probe);records[i]['fullyPaintedBody']=True;records[i]['rect']=parent.bounding_box()
            if r.get('quotedMessageId'):assert parent.locator('button[title]').get_by_text(own[r['quotedMessageId']]['body'],exact=True).evaluate(probe);records[i]['fullyPaintedQuote']=True
        fname=who+'.png';stage='screenshot';png=p.screenshot(path=dest/fname);stage='decode';img=Image.open(dest/fname).convert('RGB');assert img.size==(1496,1100) and min(ImageStat.Stat(img).stddev)>12
        result={'role':who,'authMeId':me['user']['id'],'memberRole':'member','company':'A','conversation':dm,'dmListClick':True,'observedHistoryStatus':200,'rows':records,'jumpClicks':jumps,'assets':seen,'unavailableImages':static_missing,'blockedExternalRequests':dict(blocked),'pageErrorCount':len(page_errors),'chromeVersion':proc.version,'chromiumSandbox':True,'processAndProfile':'fresh per person; tmpfs','file':fname,'sha256':hashlib.sha256(png).hexdigest(),'size':list(img.size)}; assert any(s.endswith('.js') for s in seen) and any(s.endswith('.css') for s in seen);(dest/(who+'.json')).write_text(json.dumps(result,indent=2,ensure_ascii=True)+'\n');ctx.close();proc.close()
except Exception as exc:
    # Never log URLs, browser state, raw errors or participant text. Only stage/class and aggregate state.
    print('ui_error:'+stage+':'+type(exc).__name__+':'+str(len(seen) if 'seen' in globals() else 0)+':'+str(me is not None if 'me' in globals() else False),flush=True);sys.exit(2)
