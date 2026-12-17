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
            for phase in range(3):
                with Trial().boot(folder,phase,report) as team:
                    p=browser.new_page();p.set_default_timeout(120000);p.goto(team.admin_url);p.wait_for_selector('#employees button')
                    def click(id):
                        with p.expect_response(lambda r:r.url.endswith('/'+id)) as fut:p.locator('#'+id).click()
                        res=fut.value;assert res.ok,(id,res.json().get('error'));p.wait_for_selector('body:not([aria-busy=true])')
                    def state():return team.dispatch('state',{})['A-sales']
                    if phase==0:
                        p.fill('#name','小唐');p.fill('#role','采购');click('save');click('onboard')
                        p.fill('#prompt','小唐，请介绍一下自己');click('send');expect(p.locator('article:not(.member)').last).to_contain_text('小唐',timeout=110000)
                        initial=state();assert initial['used']==1
                        click('pause');assert state()['status']=='paused';click('resume');click('restart');assert state()['used']==1
                    elif phase==1:
                        r=state();assert r['status']=='paused' and r['used']==1 and r['computer']==initial['computer']
                        p.once('dialog',lambda d:d.accept());click('renew');r=state();assert r['status']=='running' and r['used']==1 and r['computer']==initial['computer'] and r['expires']>time.time()
                        p.fill('#prompt','采购，请介绍一下自己');click('send');expect(p.locator('article:not(.member)')).to_have_count(2,timeout=110000);assert state()['used']==2
                        p.once('dialog',lambda d:d.accept());click('retire')
                    else:assert state()['status']=='retired' and state()['pid'] is None and len(team.dispatch('history',{})['rows'])==4
                    p.close()
                if phase==0:
                    # Only expire this disposable package's stopped synthetic grant, never adjust system time.
                    subprocess.run(['wsl.exe','-d','Ubuntu-22.04','-u','root','--exec','/usr/bin/python3','-IB','-c',"""import sqlite3,json,sys,re
from pathlib import Path
n=sys.argv[1];assert re.fullmatch('[0-9a-f]{16}',n)
p=Path('/var/lib/weyai-resident')/n;db=p/'team/control.sqlite'
assert db.resolve(strict=True)==db and not (p/'im/pg/postmaster.pid').exists()
with sqlite3.connect(db.as_uri()+'?mode=rw',uri=True) as c:
    s=json.loads(c.execute('SELECT data FROM snapshot WHERE id=1').fetchone()[0]);assert list(s['records'])==['A-sales'] and s['records']['A-sales']['profile']['name']=='小唐' and s['bindings']['A-sales']['computer']==sys.argv[2]
    s['expiry']['A-sales']=1;c.execute('UPDATE snapshot SET data=? WHERE id=1',(json.dumps(s),));assert json.loads(c.execute('SELECT data FROM snapshot WHERE id=1').fetchone()[0])['expiry']['A-sales']==1
""",report['nonce'],initial['computer']],check=True)
                report['steps'].append(['pause_resume_restart_expiry_fixture','renew_preserves_budget','retired_cold'][phase]);print(report['steps'][-1],flush=True)
            report['verified']=True
        finally:
            browser.close();(dest/'result.json').write_text(json.dumps(report))
            if 'nonce' in report:cleanup(report['nonce']);report['cleaned']=True;(dest/'result.json').write_text(json.dumps(report))
    print('PASS',dest.name,flush=True)
if __name__=='__main__':test(sys.argv[1])
