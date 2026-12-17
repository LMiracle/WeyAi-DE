import sys,tempfile,secrets,subprocess,json,time,os
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'de-server/resident'))
from team_start import Team
from control import Admin

def main():
    nonce=secrets.token_hex(8);print('instance',nonce,flush=True)
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel='chrome',headless=True)
        try:
            history=[];devices={}
            for phase in range(3):
                with Team(nonce,2) as team,Admin(team.dispatch,team=True) as admin:
                    page=browser.new_page();page.set_default_timeout(85000);page.goto(admin.start());page.wait_for_selector('#employees button')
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
                    state=team.dispatch('state',{});keys=list(state);assert len(keys)==2
                    a,b=keys;people={a:'小唐',b:'小夏'}
                    if phase==0:
                        for i,k in enumerate(keys):
                            choose(i);page.fill('#name',people[k]);page.fill('#role',['采购','仓储'][i]);page.fill('#memory','独立档案'+people[k]);click('save')
                        for i in range(2):choose(i);click('onboard')
                        devices={k:r['computer'] for k,r in team.dispatch('state',{}).items()};assert len(set(devices.values()))==2
                        ask('小唐，请介绍一下自己；小夏，请介绍一下自己',[a,b]);choose(1);click('pause')
                    else:
                        assert team.dispatch('history',{})['rows']==history
                        assert state[a]['computer']==devices[a] and state[a]['used']==phase and state[a]['status']=='running'
                        if phase==1:
                            assert state[b]['computer']==devices[b] and state[b]['status']=='paused' and state[b]['used']==1
                            choose(1);click('resume');click('restart');ask('@'+b+' 介绍一下自己',[b]);page.once('dialog',lambda dialog:dialog.accept());click('retire');ask('采购，请介绍一下自己',[a])
                        else:
                            assert state[b]['status']=='retired' and state[b]['pid'] is None
                            choose(0);page.once('dialog',lambda dialog:dialog.accept());click('retire')
                            assert all(r['status']=='retired' for r in team.dispatch('state',{}).values())
                    history=team.dispatch('history',{})['rows'];page.close()
                print('clean shutdown',phase,len(history),flush=True)
        finally:browser.close()
    cleanup(nonce);print('PASS',nonce,flush=True)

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
if __name__=='__main__':main()
