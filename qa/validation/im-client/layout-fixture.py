from playwright.sync_api import sync_playwright
from pathlib import Path
import json,mimetypes
base='http://127.0.0.1:18772'
with sync_playwright() as p:
 b=p.chromium.launch(channel='chrome',headless=True,args=['--proxy-server=http://127.0.0.1:1'])
 for native in [False]:
  ctx=b.new_context(viewport={'width':390 if native else 1280,'height':800})
  page=ctx.new_page();page.set_default_timeout(10000)
  errors=[];calls=[];events=[]
  page.on('pageerror',lambda e:errors.append(str(e)))
  page.on('console',lambda m:events.append(m.text) if m.type=='log' else None)
  page.add_init_script("localStorage.setItem('cumora.serverUrl','https://invalid.test');localStorage.setItem('cumora.auth.token','OLD')")
  if native:page.add_init_script("window.deIM={start:async()=>({nonce:'testnonce'}),poll:async n=>n==='testnonce'?{session:'testsession'}:{},logout:async s=>console.log(s==='testsession'?'logoutOK':'bad')}")
  def route(r):
   req=r.request
   if not req.url.startswith(base+'/'):return r.abort()
   url=req.url[len(base):]
   if url.startswith(('/api/','/sso/')):
    calls.append((url,req.method,req.headers.get('authorization'),req.post_data))
    if url=='/sso/start':return r.fulfill(json={'nonce':'testnonce','url':'https://api.weytoken.com/client/authorize?client_id=weyai-im-web&redirect_uri='+base+'/sso/callback&scope_hint=organization&code_challenge_method=S256&device_name=DE-IM+web&state='+'a'*43+'&code_challenge='+'b'*43})
    if url=='/sso/poll':return r.fulfill(json={'session':'testsession'} if len([x for x in calls if x[0]==url])>1 else {'pending':True})
    if url=='/sso/logout':return r.fulfill(json={'ok':True})
    if url=='/api/auth/me':return r.fulfill(json={'user':{'id':'me','name':'QA User'},'companies':[{'id':'one','name':'QA Company'}],'activeCompanyId':'one','readonly':False})
    if url=='/api/participants':return r.fulfill(json=[{'id':'p1','name':'Lin','kind':'agent','initial':'L','avatarBg':'#156','status':'avail'}])
    if url=='/api/conversations':return r.fulfill(json=[dict(id='d-1',title='Lin',kind='direct',members=['me','p1'],updatedAt='2026-12-17T12:00:00Z',unreadCount=0)])
    if '/messages' in url:return r.fulfill(json=[])
    return r.fulfill(status=503,json={})
   file=Path('dist/im20-lf/dist-layout')/(url[1:] or 'index.html')
   if file.is_file():return r.fulfill(path=file,content_type='application/javascript' if file.suffix=='.js' else mimetypes.guess_type(str(file))[0] or 'application/octet-stream')
   return r.abort()
  ctx.route('**/*',route)
  try:
   page.goto(base);button=page.get_by_role('button',name='使用 WeyToken 登录');button.wait_for();assert not calls
   button.click();page.get_by_text('QA Company').first.wait_for()
   from layout20 import inspect_layout
   page.bring_to_front();page.evaluate("window.focusEvents=[];document.addEventListener('focusin',e=>focusEvents.push(e.target.tagName+':'+e.target.getAttribute('aria-label')),true)")
   inspect_layout(page,Path.cwd(),print)
  finally:
   print('focus',page.evaluate('window.focusEvents?.slice(-6)'),errors[:2]);b.close()
