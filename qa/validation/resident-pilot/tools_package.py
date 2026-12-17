from pathlib import Path
import sys,os,json,time,io,secrets,subprocess,base64
from playwright.sync_api import sync_playwright,expect
from openpyxl import Workbook,load_workbook
ROOT=Path(__file__).resolve().parents[3]
sys.path[:0]=[str(ROOT/'de-server/resident'),str(Path(__file__).parent)]
from team_package import extract,cleanup,Client
from contextlib import contextmanager,closing
from urllib.parse import urlsplit
from http.client import HTTPConnection
import tempfile

class Trial:
    def command(self,op):self.cp.stdin.write((op+'\r\n').encode());self.cp.stdin.flush()
    def grant(self):
        end=time.monotonic()+130
        while not self.path.exists() and self.cp.poll() is None and time.monotonic()<end:time.sleep(.2)
        assert self.path.exists(),'NO_BROWSER'
        url=self.path.read_text();self.path.unlink();return url
    def dispatch(self,op,body):return self.admin.dispatch(op,body)
    def member(self,op,body):
        u=urlsplit(self.url)
        with closing(HTTPConnection(u.netloc,timeout=60)) as c:
            c.request('POST','/'+op,json.dumps(body),{'Origin':'http://'+u.netloc,'Content-Type':'application/json','Authorization':'Bearer '+u.fragment})
            r=c.getresponse();result=json.loads(r.read())
            if r.status!=200:raise ValueError(result['error'])
            return result
    @contextmanager
    def boot(self,folder,phase,report):
        env=dict(os.environ,BROWSER='py -3 -IB -X utf8 ../hook.py %s');self.path=folder.parent/'grant'
        self.cp=subprocess.Popen(['cmd.exe','/d','/c','Start-v1.3.cmd'],cwd=folder,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        try:
            self.command('1')
            if not phase:self.command('1')
            self.admin_url=self.grant();self.admin=Client(self.admin_url)
            n=json.loads((folder/'.de-local/team/instance.json').read_text())[0]
            assert report.setdefault('nonce',n)==n
            yield self
        finally:
            out,err=self.cp.communicate(b'0\r\n',timeout=160)
            print('shutdown',self.cp.returncode,len(err),flush=True)
            assert self.cp.returncode==0 and b'Resident v1.3 verified.' in out

def test(pin):
    dest=Path(__file__).parent/'evidence'/secrets.token_hex(8);dest.mkdir(parents=True);print('receipt',dest.name,flush=True)
    report=dict(archive=pin,steps=[]);(dest/'start.json').write_text(json.dumps(report))
    with tempfile.TemporaryDirectory(dir=ROOT.parent) as tmp,sync_playwright() as pw:
        folder=Path(tmp)/'trial';report['count']=extract(pin,folder)
        (folder.parent/'hook.py').write_text("import sys,os;from pathlib import Path;Path('../grant.part').write_text(sys.argv[1]);os.replace('../grant.part','../grant')")
        browser=pw.chromium.launch(channel='chrome',headless=True)
        try:
            for phase in range(1):
                with Trial().boot(folder,phase,report) as team:
                    p=browser.new_page();p.set_default_timeout(110000);p.goto(team.admin_url);p.wait_for_selector('#employees button')
                    def click(id):
                        with p.expect_response(lambda r:r.url.endswith('/'+id)) as fut:p.locator('#'+id).click()
                        res=fut.value;assert res.ok,(id,res.json().get('error'));p.wait_for_selector('body:not([aria-busy=true])')
                    p.fill('#name','小陈');p.fill('#role','销售');click('save');click('onboard')
                    m=browser.new_page();m.set_default_timeout(110000);team.command('3');team.url=team.grant();m.goto(team.url);m.wait_for_selector('#roster button');assert '#' not in m.url
                    def post(text):
                        m.fill('#prompt',text)
                        with m.expect_response(lambda r:r.url.endswith('/send')) as fut:m.click('#send')
                        assert fut.value.ok,fut.value.json().get('error');return fut.value.json()['id']
                    def wait(mid,word):
                        try:expect(m.locator('article[data-quote="'+mid+'"]').filter(has_text=word).last).to_be_visible(timeout=92000)
                        except Exception:
                            print('failed',word,m.locator('#notice').inner_text(),m.locator('#messages').inner_text()[-260:],flush=True);raise
                        report['steps'].append([phase,word]);print('verified',word,flush=True)
                    m.locator('#roster button').nth(1).click()
                    for query,word in [('请用 Python 实际运行 print(173 * 319)，打印计算结果。','执行成功。'),('能帮我获取百度热搜吗？','百度热搜榜')]:
                        mid=post(query);wait(mid,word)
                        reply=next(r['body'] for r in team.member('history',dict(employee='A-sales'))['rows'] if r['quote']==mid)
                        if word=='执行成功。':assert str(173*319) in reply
                        else:assert '10. ' in reply and 'top.baidu.com' in reply
                    p.once('dialog',lambda d:d.accept());click('retire');p.close();m.close()
            report['verified']=True
        finally:
            browser.close();(dest/'result.json').write_text(json.dumps(report))
            if 'nonce' in report:cleanup(report['nonce']);report['cleaned']=True;(dest/'result.json').write_text(json.dumps(report))
    print('PASS',dest.name,flush=True)
if __name__=='__main__':test(sys.argv[1])
