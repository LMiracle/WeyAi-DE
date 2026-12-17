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
            for phase in range(2):
                with Trial().boot(folder,phase,report) as team:
                    p=browser.new_page();p.set_default_timeout(100000);p.goto(team.admin_url);p.wait_for_selector('#employees button')
                    def click(id):
                        with p.expect_response(lambda r:r.url.endswith('/'+id)) as fut:p.locator('#'+id).click()
                        res=fut.value;assert res.ok,(id,res.json().get('error'));p.wait_for_selector('body:not([aria-busy=true])')
                    def choose(i):p.locator('#employees button').nth(i).click()
                    if not phase:
                        p.fill('#name','小林');p.fill('#role','财务');click('save');click('onboard');click('add');choose(1)
                        p.fill('#name','小陈');p.fill('#role','销售');p.fill('#memory','我的上司是MJB。');click('save');click('onboard')
                    s=team.dispatch('state',{});a,b=s;assert s[b]['status']=='running'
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
                    def workbook(rank):
                        with m.expect_download() as ev:m.locator('article.agent button').last.click()
                        book=load_workbook(io.BytesIO(ev.value.path().read_bytes()),read_only=True);rows=[list(t.values) for t in book.worksheets];book.close()
                        assert any(any('华东' in r and 280 in r for r in tab) for tab in rows)
                        if rank:assert rows[-1][1:]==[(1,'小李',280),(2,'小王',240)]
                    if not phase:
                        group=post('小林，请介绍一下自己；小陈，请介绍一下自己');wait(group,'小陈');wait(group,'小林')
                        m.locator('#roster button').nth(2).click();wait(post('你的上司是谁？'),'MJB')
                        book=Workbook();sheet=book.active;sheet.append(['区域','销售人员','销售额'])
                        for row in [('华东','小李',150),('华南','小王',240),('华东','小李',130)]:sheet.append(row)
                        data=io.BytesIO();book.save(data);m.locator('#file').set_input_files(dict(name='sales.xlsx',mimeType='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',buffer=data.getvalue()))
                        wait(post('请按区域汇总销售额，生成Excel报表发给我。'),'已生成汇总表');workbook(False)
                        before=team.dispatch('state',{});assert before[b]['pid']==s[b]['pid'] and before[b]['used']>=3
                        assert not any('MJB' in x['body'] for x in team.member('history',{})['rows']);team.command('2');time.sleep(1)
                        try:team.dispatch('state',{})
                        except OSError:pass
                        else:raise AssertionError('admin still available')
                        m.locator('#roster button').first.click();wait(post('@'+a+' 介绍一下自己'),'小林')
                    else:
                        assert s[b]['computer']==before[b]['computer'] and s[b]['used']==before[b]['used']
                        m.locator('#roster button').nth(2).click();expect(m.locator('#messages')).to_contain_text('MJB');workbook(False)
                        wait(post('再按销售人员汇总销售额并降序排名，保留原有汇总，增加一个工作表，发给我。'),'已追加排名表');workbook(True)
                        choose(1);p.once('dialog',lambda d:d.accept());click('retire');assert team.dispatch('state',{})[b]['status']=='retired'
                        assert len(team.member('history',dict(employee=b))['rows'])>0
                        try:team.member('send',dict(employee=b,text='离职后禁止发送'))
                        except ValueError as e:assert str(e)=='NOT_RUNNING'
                        else:raise AssertionError('retired write')
                        m.locator('#roster button').first.click();wait(post('财务，请介绍一下自己'),'小林')
                        choose(0);p.once('dialog',lambda d:d.accept());click('retire')
                    p.close();m.close()
                print('cold stop',phase,flush=True)
            report['verified']=True
        finally:
            browser.close();(dest/'result.json').write_text(json.dumps(report))
            if 'nonce' in report:cleanup(report['nonce']);report['cleaned']=True;(dest/'result.json').write_text(json.dumps(report))
    print('PASS',dest.name,flush=True)
if __name__=='__main__':test(sys.argv[1])
