"""Start the actual CMD in a clean extraction, choose isolated Chrome via BROWSER."""
from pathlib import Path
import hashlib,os,json,sys,subprocess as sp,tempfile,zipfile,re,secrets
ROOT=Path(__file__).resolve().parents[3]

def extract(pin,folder):
    path=ROOT/'dist'/('WeyAi-DE-v1.3-pilot-'+pin[:16]+'.zip')
    with path.open('rb') as f:assert hashlib.file_digest(f,'sha256').hexdigest()==pin
    folder.mkdir()
    with zipfile.ZipFile(path) as z:
        names=z.namelist();assert len(names)==len(set(n.casefold() for n in names))
        manifest=json.loads(z.read('manifest.json'))
        assert set(names)==set(manifest['files'])|{'Start-v1.3.cmd','manifest.json'}
        for name in names:
            out=folder/name
            assert out.resolve()==out and out.is_relative_to(folder) and ':' not in name and not name.startswith('.de-local')
            out.parent.mkdir(parents=True,exist_ok=True)
            raw=z.read(name)
            with out.open('xb') as stream:stream.write(raw)
            assert out.read_bytes()==raw
        return len(names)


import time,subprocess
from playwright.sync_api import sync_playwright,expect
from urllib.parse import urlsplit
from http.client import HTTPConnection
from contextlib import closing
class Client:
    def __init__(self,url):self.u=urlsplit(url)
    def dispatch(self,op,body):
        with closing(HTTPConnection(self.u.netloc,timeout=85)) as c:
            c.request('GET','/'+op,headers={'Authorization':'Bearer '+self.u.fragment});r=c.getresponse();assert r.status==200;return json.loads(r.read())

def cleanup(nonce):
    import re
    assert re.fullmatch('[0-9a-f]{16}',nonce)
    subprocess.run(['wsl.exe','-d','Ubuntu-22.04','-u','root','--exec','/usr/bin/python3','-IB','-c',"""from pathlib import Path
import sys,shutil
p=Path('/var/lib/weyai-resident')/sys.argv[1]
assert p.is_dir() and p.resolve()==p and not (p/'im/pg/postmaster.pid').exists()
for f in Path('/proc').glob('[0-9]*/mountinfo'):
    try:
        if any(line.startswith('State:') and 'zombie' in line for line in (f.parent/'status').read_text().splitlines()):continue
        assert str(p) not in f.read_text(errors='ignore')
    except (FileNotFoundError,ProcessLookupError):continue
shutil.rmtree(p);assert not p.exists()
""",nonce],check=True)

def test(pin):
    dest=Path(__file__).parent/'evidence'/secrets.token_hex(8);dest.mkdir(parents=True)
    print('receipt',dest.name,flush=True)
    report={'archive':pin,'steps':[]};(dest/'start.json').write_text(json.dumps(report))
    with tempfile.TemporaryDirectory(dir=ROOT.parent) as tmp,sync_playwright() as pw:
        directory=Path(tmp);folder=directory/'trial';report['count']=extract(pin,folder)
        env=dict(os.environ,BROWSER='py -3 -IB -X utf8 ../hook.py %s')
        (directory/'hook.py').write_text("import sys,os;from pathlib import Path;Path('../grant.part').write_text(sys.argv[1]);os.replace('../grant.part','../grant')")
        browser=pw.chromium.launch(channel='chrome',headless=True);history=[];devices={};nonce=None
        try:
            for phase in range(2):
                cp=sp.Popen(['cmd.exe','/d','/c','Start-v1.3.cmd'],cwd=folder,env=env,stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.PIPE)
                try:
                    cp.stdin.write(b'1\r\n'+(b'3\r\n' if phase==0 else b''));cp.stdin.flush()
                    grant=directory/'grant';end=time.monotonic()+130
                    while not grant.exists() and cp.poll() is None and time.monotonic()<end:time.sleep(.25)
                    keyfile=folder/'.de-local/team/instance.json'
                    if keyfile.exists():nonce=json.loads(keyfile.read_text())[0];report['nonce']=nonce
                    if not grant.exists():raise RuntimeError('NO_BROWSER')
                    url=grant.read_text();grant.unlink();team=Client(url)
                    page=browser.new_page();page.set_default_timeout(85000);page.goto(url);page.wait_for_selector('#employees button');assert '#' not in page.url
                    def click(action):
                        with page.expect_response(lambda r:r.url.endswith('/'+action)) as res:page.locator('#'+action).click()
                        assert res.value.status==200,(action,res.value.json().get('error'));page.wait_for_selector('body:not([aria-busy=true])')
                    def choose(i):page.locator('#employees button').nth(i).click()
                    def ask(text,authors):
                        page.locator('#prompt').fill(text);click('send');deadline=time.monotonic()+140
                        while time.monotonic()<deadline:
                            data=team.dispatch('history',{});origin=next((m['id'] for m in data['rows'] if m['body']==text),None)
                            replies=[r for r in data['rows'] if origin and r['quote']==origin]
                            if len(replies)>=len(authors):break
                            time.sleep(.5)
                        assert sorted(r['author'] for r in replies)==sorted(authors),[(r['author'],r['body']) for r in replies]
                        for r in replies:assert people[r['author']] in r['body'],r['body']
                        for k in authors:expect(page.locator('#messages')).to_contain_text(people[k],timeout=6000)
                        print('native replies',authors,flush=True)
                    state=team.dispatch('state',{});keys=list(state);assert len(keys)==3
                    a,b,c=keys;people={a:'小陈',b:'小林',c:'小王'}
                    if phase==0:
                        for i,k in enumerate(keys):
                            choose(i);page.fill('#name',people[k]);page.fill('#role',['销售','财务','销售'][i]);page.fill('#memory','私有'+people[k]);
                            if i==1:page.check('#contact')
                            click('save')
                        for i in range(3):choose(i);click('onboard')
                        state=team.dispatch('state',{});devices={k:r['computer'] for k,r in state.items()};assert len(set(devices.values()))==3
                        assert state[b]['contact'] and not state[a]['contact']
                        ask('小陈，请介绍一下自己；小林，请介绍一下自己；小王，请介绍一下自己',[a,b,c])
                        page.fill('#prompt','销售，请说明进度');click('send');expect(page.locator('#messages')).to_contain_text('请明确要哪位同事处理',timeout=25000)
                        rows=team.dispatch('history',{})['rows'];assert len(rows)==6 and rows[-1]['author']==b and rows[-1]['quote']==rows[-2]['id']
                        assert all(x['used']==1 for x in team.dispatch('state',{}).values())
                        choose(2);page.once('dialog',lambda dialog:dialog.accept());click('retire')
                    else:
                        assert team.dispatch('history',{})['rows']==history and state[c]['status']=='retired'
                        assert all(state[k]['computer']==devices[k] for k in (a,b))
                        ask('销售，请介绍一下自己；财务，请介绍一下自己',[a,b]);
                        for i in (0,1):
                            choose(i);page.once('dialog',lambda dialog:dialog.accept());click('retire')
                        assert all(r['status']=='retired' for r in team.dispatch('state',{}).values())
                    history=team.dispatch('history',{})['rows'];page.close()

                    report['steps'].append(dict(phase=phase,rows=len(history),states=[x['status'] for x in team.dispatch('state',{}).values()]))
                finally:
                    out,err=cp.communicate(b'0\r\n',timeout=140)
                    if cp.returncode:print('launcher failed',cp.returncode,err.decode('utf8','replace')[-1200:],flush=True)
                    assert cp.returncode==0 and b'Resident v1.3 verified.' in out
                print(report['steps'][-1],flush=True)
            report['verified']=True
        finally:
            browser.close();(dest/'result.json').write_text(json.dumps(report))
            if nonce:cleanup(nonce);report['cleaned']=True;(dest/'result.json').write_text(json.dumps(report))
    print('PASS',dest.name)
if __name__=='__main__':test(sys.argv[1])
