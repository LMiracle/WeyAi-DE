"""Private browser: product activation button → navigation → original Cumora composer."""
import hashlib
import json
import os
import re
import socket
import sys
import time
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


def need(ok, code):
    if not ok:
        raise ValueError(code)


def drive(f, out):
    need(os.getresuid()==(61132,)*3 and not os.getgroups() and not os.path.exists('/mnt') and
         {n for _,n in socket.if_nameindex()}=={'lo'},'BROWSER_SCOPE')
    need(all(type(f[x]) is int and 0<f[x]<65536 for x in ('console','im')), 'BROWSER_PORTS')
    admin=f"http://127.0.0.1:{f['console']}"
    im=f"http://127.0.0.1:{f['im']}"
    route=admin+f"/api/tenants/{f['org']}/employees/{f['employee']}"
    chat=route+'/chat/'+f['digest']
    auto_pair=f.get('pair_onboard') is True
    action=route+('/onboard' if auto_pair else '/activate')
    messages=im+f"/api/conversations/{f['room']}/messages"
    armed=set()
    frames=[]
    asset_hashes={}
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path='/opt/google/chrome/chrome',headless=True,chromium_sandbox=True,
            timeout=15000,args=['--disable-background-networking','--disable-component-update','--disable-breakpad',
                                '--disable-crash-reporter','--no-proxy-server','--lang=en-US',
                                '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1'])
        try:
            ctx=browser.new_context(locale='en-US',viewport={'width':1496,'height':1000},service_workers='block')
            ctx.set_default_timeout(10000)
            sandbox=ctx.new_page()
            sandbox.goto('chrome://sandbox',wait_until='domcontentloaded')
            expect(sandbox.get_by_text('You are adequately sandboxed.',exact=True)).to_be_visible()
            sandbox.close()
            out['chrome_version']=browser.version
            out['sandbox']=True
            def guard(r):
                q=r.request
                url=q.url
                if not (url.startswith(admin+'/') or ('chat' in armed and url.startswith(im+'/'))):
                    out['outside_attempts']+=1
                    return r.abort()
                if q.method=='POST':
                    if url==admin+'/api/session' and not out.get('session_post'):
                        out['session_post']=1
                    elif url==action and 'start' in armed and out['activate_posts']==0:
                        need(q.post_data_json=={'digest':f['digest']},'ACTIVATE_PAYLOAD')
                        out['activate_posts']+=1
                    elif url==messages and 'send' in armed and out['message_posts']==0:
                        if q.post_data_json.get('body')!=f['question'] or q.post_data_json.get('quotedMessageId') is not None:
                            out['rejected_write']+=1
                            return r.abort()
                        out['message_posts']+=1
                    elif 'chat' in armed and url==im+'/api/auth/ws-ticket':
                        out['ws_ticket_posts']=out.get('ws_ticket_posts',0)+1
                        if out['ws_ticket_posts']>5: return r.abort()
                    elif ('room' in armed and url in (messages.removesuffix('/messages')+'/read',
                                                       messages.removesuffix('/messages')+'/typing')):
                        out['room_metadata_posts']=out.get('room_metadata_posts',0)+1
                        if out['room_metadata_posts']>15: return r.abort()
                    else:
                        out['rejected_write']+=1
                        return r.abort()
                elif q.method not in ('GET','HEAD') or (url==chat and 'chat' not in armed):
                    return r.abort()
                r.continue_()
            ctx.route('**/*',guard)
            def ws_guard(r):
                u=urlsplit(r.url)
                if 'chat' in armed and (u.scheme,u.netloc,u.path)==('ws',urlsplit(im).netloc,'/ws'):
                    r.connect_to_server()
                else:
                    r.close()
            ctx.route_web_socket('**/*',ws_guard)
            ctx.add_init_script('if(location.origin==='+json.dumps(im)+') {localStorage.setItem("cumora.auth.token",'+
                json.dumps(f.pop('member'))+');localStorage.setItem("cumora.auth.company",'+json.dumps(f['workspace'])+');}')
            def receive(raw):
                try: packet=json.loads(raw)
                except (ValueError,TypeError): return
                if isinstance(packet,dict) and packet.get('type') in ('hello','message.new') and len(frames)<512:
                    frames.append(packet)
            def attach(page):
                page.on('websocket',lambda ws:ws.on('framereceived',receive))
            def observe(response):
                if not response.url.startswith(im+'/') or not response.ok: return
                leaf=urlsplit(response.url).path.lstrip('/') or 'index.html'
                if leaf in f['assets']:
                    asset_hashes[leaf]=hashlib.sha256(response.body()).hexdigest()
            # A popup's first Document can complete before its Page event.
            ctx.on('response',observe)
            page=ctx.new_page()
            attach(page)
            ctx.on('page',attach)
            def wait_until(fn, seconds, code):
                end=time.monotonic()+seconds
                while time.monotonic()<end:
                    value=fn()
                    if value is not None:return value
                    page.evaluate('() => new Promise(r => setTimeout(r,80))')
                raise ValueError(code)
            out['stage']='admin_open'
            page.goto(admin+'/#'+f.pop('grant'),wait_until='domcontentloaded')
            expect(page.locator('#actor')).to_have_text(f.get('actor','qa-chat-admin'))
            row=page.locator('#roster button').filter(has_text=' · '+f['employee'])
            with page.expect_response(lambda r:r.url==route and r.ok) as detail:
                row.click()
            data=detail.value.json()
            need(data['digest']==f['digest'] and data['activation']==('pair_available' if auto_pair else 'available') and data['delivery']['state']==('authorized' if auto_pair else 'config_installed'),
                 'ADMIN_BINDING')
            expect(page.locator('#imChat')).to_be_hidden()
            out['online_link_initially_hidden']=True
            out['stage']='activate'
            armed.add('start')
            if auto_pair:
                def confirm(d):
                    if (d.type=='confirm' and f['owner'] in d.message and f['employee'] in d.message and '配对' in d.message and not out.get('confirmed')):
                        out['confirmed']=1;d.accept()
                    else:d.dismiss()
                page.on('dialog',confirm)
            with page.expect_response(lambda r:r.url==action and r.request.method=='POST',timeout=50000) as activation:
                page.locator('#onboard' if auto_pair else '#activate').click()
            response=activation.value
            data=response.json()
            out['start_http']=response.status
            if not response.ok:out['start_error']=data.get('error')
            need(response.status==202 and data=={'digest':f['digest'],'state':'start_requested'},'START_RECEIPT')
            out['stage']='live_gate'
            expect(page.locator('#imChat')).to_be_visible(timeout=42000)
            if auto_pair:
                # Obtain generated IDs via the real detail GET, never seed a device or room.
                fresh=page.request.get(route).json();binding=fresh['departure']['deployment']
                need(fresh['digest']==f['digest'] and fresh['profile']['owner']==f['owner'],'FRESH_OWNER')
                need(binding['digest']==f['digest'] and binding['tenant']==f['org'] and binding['employee']==f['employee'] and binding['workspace']==f['workspace'],'FRESH_BINDING')
                f['room'],f['computer']=binding['room'],binding['computer'];messages=im+f"/api/conversations/{f['room']}/messages"
                out['room']=f['room'];out['computer']=f['computer']
            expect(page.locator('#imStatus')).to_contain_text(f['computer'])
            expect(page.locator('#imChat')).to_have_attribute('href',urlsplit(chat).path)
            if f['diagnose_start']:
                out['stage']='diagnostic_online'
                return
            out['stage']='admin_link'
            armed.add('chat')
            # The native console's link opens a new window; observe the 303
            # across the browser context, never navigate to Cumora by hand.
            with ctx.expect_event('response',lambda r:r.url==chat and r.status==303) as nav, \
                 ctx.expect_event('response',lambda r:r.url==im+'/api/auth/me' and r.ok) as identity:
                page.locator('#imChat').click()
            need(nav.value.headers.get('location')==im+'/','NATIVE_REDIRECT')
            out['link_http']=nav.value.status
            native=identity.value.frame.page
            expect(native).to_have_url(im+'/')
            who=identity.value.json()
            need(who['user']['id']==f['owner'] and [(c['id'],c['role']) for c in who['companies']]==[(f['workspace'],'member')],
                 'NATIVE_MEMBER_IDENTITY')
            out['member']={'id':f['owner'],'role':'member','workspace':f['workspace']}
            wait_until(lambda:next((r for r in frames if r['type']=='hello'),None),12,'NATIVE_WS_HELLO')
            out['stage']='native_room'
            armed.add('room')
            target=native.locator('div.cursor-pointer.grid').filter(has=native.get_by_text('Agent '+f['employee'],exact=True))
            with native.expect_response(lambda r:r.url.split('?')[0]==messages and r.request.method=='GET' and r.ok) as history:
                target.click()
            need(history.value.json()==[],'NATIVE_ROOM_NOT_EMPTY')
            out['assets']=asset_hashes
            need('index.html' in asset_hashes and any(a.endswith('.js') for a in asset_hashes) and
                 any(a.endswith('.css') for a in asset_hashes) and all(f['assets'][a]==h for a,h in asset_hashes.items()),
                 'NATIVE_ASSET_HASHES')
            out['stage']='native_send'
            composer=native.get_by_role('textbox',name='Message composer',exact=True)
            composer.click()
            composer.fill(f['question'])
            armed.add('send')
            with native.expect_response(lambda r:r.url==messages and r.request.method=='POST') as accepted:
                native.get_by_role('button',name='Send',exact=True).click()
            out['message_http']=accepted.value.status
            need(accepted.value.status==202,'NATIVE_SEND_HTTP')
            mid=accepted.value.json()['id']
            need(re.fullmatch('[A-Za-z0-9_-]{1,128}',mid),'NATIVE_MESSAGE_ID')
            out['origin']=mid
            origin=native.locator(f'[data-msg-id="{mid}"]')
            expect(origin.get_by_text(f['question'],exact=True)).to_be_visible()
            out['stage']='native_quote'
            def reply():
                for event in frames:
                    if (event.get('type'),event.get('companyId'),event.get('conversationId'))!=('message.new',f['workspace'],f['room']):continue
                    m=event.get('message',{})
                    if (m.get('authorId'),m.get('conversationId'),m.get('quotedMessageId'))==(f['employee'],f['room'],mid):return m
            m=wait_until(reply,85,'REPLY_WS_TIMEOUT')
            rid=m['id']
            need(re.fullmatch('[A-Za-z0-9_-]{1,128}',rid) and rid!=mid and m['kind']=='text' and m['body']==f['answer'] and
                 m['quoted']['id']==mid and m['quoted']['body']==f['question'],'NATIVE_QUOTE_FRAME')
            out['reply']=rid
            r=native.locator(f'[data-msg-id="{rid}"]')
            expect(r.get_by_text(f['answer'],exact=True)).to_be_visible()
            q=r.get_by_title('Jump to original',exact=True)
            expect(q.get_by_text(f['question'],exact=True)).to_be_visible()
            q.click()
            expect(origin.locator(f'[id="m-{mid}"].quote-jump-flash')).to_be_visible(timeout=2500)
            out['quote_jump']=True
            need(out['activate_posts']==out['message_posts']==1 and out['rejected_write']==0,'BROWSER_WRITE_COUNTS')
            out['stage']='done'
            ctx.close()
        finally:
            browser.close()


if __name__=='__main__':
    out=dict(stage='browser_admission',activate_posts=0,message_posts=0,rejected_write=0,outside_attempts=0)
    code=0
    try:
        drive(json.load(sys.stdin),out)
    except Exception as exc:
        s=str(exc)
        out['error']=s if re.fullmatch('[A-Z][A-Z_0-9]{2,80}',s) else type(exc).__name__
        code=2
    print(json.dumps(out),flush=True)
    sys.exit(code)
