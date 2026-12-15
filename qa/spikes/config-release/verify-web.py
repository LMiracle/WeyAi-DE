"""Run with Python + websocket-client and Node 26. Only ephemeral localhost app and browser profile."""
import base64, json, os, secrets, sqlite3, subprocess, sys, tempfile, time, shutil
from pathlib import Path
from websocket import create_connection
ROOT=Path(__file__).resolve().parents[3]; out=Path(sys.argv[1]).resolve(); out.mkdir(parents=True,exist_ok=False); db=out/'web.sqlite'; keys={k:secrets.token_hex(32) for k in ('author-A','reviewer-A','reviewer-B')}; steps=[]; statuses=[]; errors=[]; client=None; chrome=None; profile=None
srv=subprocess.Popen(['node',str(Path(__file__).with_name('local-web.mjs')),str(db)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,encoding='utf-8');srv.stdin.write(json.dumps(keys));srv.stdin.close()
try:
 port=json.loads(srv.stdout.readline())['port']; origin=f'http://127.0.0.1:{port}'; scratch=Path(os.environ['LOCALAPPDATA'])/'hermes/cache/scratch'; profile=Path(tempfile.mkdtemp(prefix='wey-de-ui-',dir=scratch));exe=Path(os.environ.get('DE_TEST_CHROME',r'C:\Program Files\Google\Chrome\Application\chrome.exe'))
 chrome=subprocess.Popen([str(exe),'--headless=new','--disable-gpu','--disable-background-networking','--disable-extensions','--no-first-run','--no-default-browser-check','--disable-sync','--disable-component-update','--remote-debugging-address=127.0.0.1','--remote-debugging-port=0',f'--user-data-dir={profile}','about:blank'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
 portfile=profile/'DevToolsActivePort';end=time.monotonic()+15
 while not portfile.is_file() and time.monotonic()<end:time.sleep(.05)
 cport,path=portfile.read_text().splitlines()[:2];client=create_connection('ws://127.0.0.1:'+cport+path,suppress_origin=True,timeout=12,http_no_proxy=['127.0.0.1']);seq=0
 def rpc(method,params=None,s=None):
  global seq
  seq+=1; n=seq; packet={'id':n,'method':method,'params':params or {}};packet.update({'sessionId':s} if s else {});client.send(json.dumps(packet));
  while True:
   msg=json.loads(client.recv());
   if msg.get('method')=='Network.responseReceived':
    v=msg['params'];u=v['response']['url'];
    if v.get('type')=='Document' and u.startswith(origin+'/'):statuses.append([u[len(origin):],int(v['response']['status'])]);
   if msg.get('id')==n:
    if 'error' in msg:raise RuntimeError((method,msg['error']['code']))
    return msg['result']
 def session(actor):
  b=rpc('Target.createBrowserContext')['browserContextId']; tid=rpc('Target.createTarget',{'browserContextId':b,'url':'about:blank'})['targetId'];s=rpc('Target.attachToTarget',{'targetId':tid,'flatten':True})['sessionId'];rpc('Network.enable',s=s);rpc('Page.enable',s=s);r=rpc('Network.setCookie',{'name':'de_spike_session','value':keys[actor],'url':origin,'httpOnly':True,'sameSite':'Strict'},s);assert r['success'];return s
 def val(s,x):return rpc('Runtime.evaluate',{'expression':x,'returnByValue':True},s).get('result',{}).get('value')
 def wait(s,x):
  end=time.monotonic()+8
  while time.monotonic()<end:
   if val(s,x):return
   time.sleep(.05)
  raise AssertionError((x,val(s,'document.title'),val(s,'document.body?.innerText')[:300]))
 def go(s,path):rpc('Page.navigate',{'url':origin+path},s)
 def click(s,selector):
  xy=val(s,'(()=>{let r=document.querySelector('+json.dumps(selector)+').getBoundingClientRect();return [r.x+r.width/2,r.y+r.height/2]})()');assert xy;
  for ev in ['mousePressed','mouseReleased']:rpc('Input.dispatchMouseEvent',{'type':ev,'button':'left','clickCount':1,'x':xy[0],'y':xy[1]},s)
 def shot(s,name):(out/name).write_bytes(base64.b64decode(rpc('Page.captureScreenshot',{'format':'png'},s)['data']))
 def sql(q):
  d=sqlite3.connect(db.as_uri()+'?mode=ro',uri=True)
  try:return d.execute(q).fetchall()
  finally:d.close()
 ver=rpc('Browser.getVersion')['product']; editor=session('author-A');reviewer=session('reviewer-A');other=session('reviewer-B');go(editor,'/edit');wait(editor,"document.querySelector('#rev')?.textContent==='0'");click(editor,'#save');wait(editor,"document.querySelector('#rev')?.textContent==='1'");go(reviewer,'/review');wait(reviewer,"document.querySelector('#owner')?.textContent==='负责人：A-manager'");steps.append('original A reviewer page keeps revision 1 open');
 val(editor,"document.querySelector('select').value='A-backup';document.querySelector('[name=rules]').value='只允许返回汇总';true");click(editor,'#save');wait(editor,"document.querySelector('#rev')?.textContent==='2'");rpc('Page.reload',{},editor);wait(editor,"document.readyState==='complete' && document.querySelector('select')?.value==='A-backup' && document.querySelector('[name=rules]')?.value==='只允许返回汇总'");steps.append('editor persisted changed owner and rule, reload reads revision 2');
 click(reviewer,'#approve');wait(reviewer,"document.title==='配置已变化'");assert ['/approve',409] in statuses;assert sql('select count(*) from approved')==[(0,)];steps.append('old browser confirmation returned 409 and SQL count stayed zero');shot(reviewer,'stale.png');
 go(other,'/review');wait(other,"document.title==='未找到'");assert ['/review',404] in statuses and 'A-backup' not in val(other,'document.body.innerText');steps.append('B reviewer normal review screen did not show A draft');
 click(reviewer,'#refresh');wait(reviewer,"document.querySelector('#rev')?.textContent==='2' && document.querySelector('#changes')?.textContent==='与上版不同：负责人、操作红线'");shot(reviewer,'review.png');click(reviewer,'#approve');wait(reviewer,"document.querySelector('#approved')?.textContent.includes('已批准版本 2')");shot(reviewer,'approved.png');assert ['/approve',200] in statuses;rows=sql('select tenant,employee,revision,approver,snapshot from approved');assert len(rows)==1 and rows[0][:4]==('A','A-sales',2,'reviewer-A');config=json.loads(rows[0][4]);assert config['owner']=='A-backup' and config['rules']=='只允许返回汇总';steps.append('reviewer approved revised snapshot; independent read-only SQL confirms one approved version');print(json.dumps({'browser':ver,'scope':'loopback test HTML -> HTTP -> local SQLite, synthetic principals','steps':steps,'httpDocuments':statuses,'approved':list(rows[0][:4]),'owner':config['owner'],'rules':config['rules']},ensure_ascii=True));
finally:
 if client:
  try:client.send(json.dumps({'id':999999,'method':'Browser.close'}));client.close()
  except Exception:pass
 if chrome:
  try:chrome.wait(timeout=4)
  except subprocess.TimeoutExpired:chrome.terminate();chrome.wait(timeout=5)
 srv.terminate();srv.wait(timeout=5)
 if profile:shutil.rmtree(profile,ignore_errors=True)
