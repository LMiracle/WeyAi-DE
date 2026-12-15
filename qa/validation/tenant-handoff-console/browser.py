from playwright.sync_api import sync_playwright,expect
from urllib.parse import urlsplit
from hashlib import sha256
import json,os,sys

def tell(stage,data):print(json.dumps({'stage':stage,'data':data},ensure_ascii=True),flush=True)
def wait(stage):assert sys.stdin.readline().strip()==stage

def main():
    f=json.loads(sys.stdin.readline());origin=f['origin'].rstrip('/');assert urlsplit(origin).hostname=='127.0.0.1' and urlsplit(origin).path=='';stage='launch';assert os.getuid()==61132 and not os.path.exists('/mnt');wire=[];outside=[];assets=set();diag=[];rows=[]
    try:
        with sync_playwright() as pw:
            b=pw.chromium.launch(executable_path='/opt/google/chrome/chrome',headless=True,chromium_sandbox=True,args=['--disable-background-networking','--disable-component-update','--disable-breakpad','--disable-crash-reporter','--no-proxy-server','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1']);ctx=b.new_context(viewport={'width':1350,'height':950},service_workers='block');ctx.set_default_timeout(10000)
            try:
                def guard(r):
                    if r.request.url.startswith(origin+'/'):return r.continue_()
                    outside.append(True);return r.abort()
                ctx.route('**/*',guard);p=ctx.new_page();p.goto('chrome://sandbox');expect(p.get_by_text('You are adequately sandboxed.',exact=True)).to_be_visible();
                def seen(r):
                    path=urlsplit(r.url).path
                    if path in f['assets'] and r.ok and sha256(r.body()).hexdigest()==f['assets'][path]:assets.add(path)
                    if '/handoff/' in path and r.request.method=='POST':
                        body=r.request.post_data_json;assert set(body)==({'host'} if path.endswith('/preview') else {'id'});wire.append([path.rsplit('/',1)[1],r.status])
                p.on('response',seen);p.on('response',lambda r:diag.append([urlsplit(r.url).path,r.status]) if urlsplit(r.url).path.startswith('/api/') else None);p.goto(origin+'/#'+f['grant']);stage='login';expect(p.locator('#actor')).to_have_text('local-operator');stage='roster';roster=p.locator('#roster button').filter(has_text='A-sales');expect(roster).to_be_visible();rows.append(roster.inner_text()[:60]);stage='detail';roster.click();stage='handoff_link';p.get_by_role('link',name='管理换机').click();expect(p.locator('#identity')).to_contain_text('IM 工作区：A');stage='cancel';p.get_by_role('button',name='预览换机').click();expect(p.locator('#scope')).to_contain_text(f['src']);expect(p.locator('#scope')).to_contain_text(f['dst']);expect(p.locator('#versions')).to_contain_text(f['generation']);p.get_by_role('button',name='取消',exact=True).click();expect(p.locator('#status')).to_contain_text('已取消');tell('cancelled',dict(wire=wire));wait('continue');stage='confirm';p.get_by_role('button',name='预览换机').click();p.get_by_role('button',name='确认此次换机').click();expect(p.locator('#history article')).to_have_count(1);expect(p.locator('#history article')).to_contain_text('曾确认换机成功');op=p.locator('#history code').inner_text();p.reload();expect(p.locator('#history article')).to_contain_text('当前分配：本页尚未核对');expect(p.locator('#history code')).to_have_text(op);p.get_by_role('button',name='只读核对').click();expect(p.locator('#history')).to_contain_text('员工当前在目标设备');tell('matched',dict(id=op,wire=wire));wait('later');stage='superseded';p.get_by_role('button',name='只读核对').click();expect(p.locator('#history')).to_contain_text('本次核对：已被后续分配取代');expect(p.locator('#history code')).to_have_text(op);p.reload();expect(p.locator('#history article')).to_contain_text('历史：曾成功，现已被后续分配取代');expect(p.locator('#history article')).to_contain_text('当前分配：本页尚未核对');assert not outside and assets==set(f['assets']);tell('verified',dict(id=op,wire=wire,assets=sorted(assets),outside=len(outside)))
            finally:ctx.close();b.close()
    except Exception as e:tell('failed',dict(stage=stage,kind=type(e).__name__,http=diag[-16:],roster=rows));sys.exit(2)
if __name__=='__main__':main()
