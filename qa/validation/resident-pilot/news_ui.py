"""Isolated real Chrome -> admin -> Cumora -> signed worker. No upload before onboarding."""
from pathlib import Path
import json, re, secrets, subprocess, sys, tempfile
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'de-server/resident'))


def browser():
    from playwright.sync_api import sync_playwright,expect
    stage='start';codes=[]
    try:
        with sync_playwright() as pw:
            chrome=pw.chromium.launch(channel='chrome',headless=True,args=['--proxy-server=http://127.0.0.1:9'])
            ctx=chrome.new_context(locale='zh-CN',viewport={'width':1400,'height':940})
            page=ctx.new_page()
            page.on('response',lambda r:codes.append([r.url.split('/')[-1],r.status]) if r.request.method=='POST' and r.url.split('/')[-1] in ('save','onboard','chat','pause','resume','restart','retire') else None)
            page.goto(input().strip())
            status=page.get_by_test_id('employee-status')
            def button(name):return page.get_by_role('button',name=name,exact=True)
            stage='draft';expect(status).to_have_text('草稿')
            expect(page.locator('#model')).to_have_value('online')
            expect(page.locator('#current-model')).to_contain_text('gpt-6.2-sol')
            page.locator('#model').select_option('local')
            page.locator('#name').fill('华东销售助理')
            assert page.locator('#skill,#region,input[type=file]').count()==0
            stage='save'
            button('保存草稿').click();expect(button('办理入职')).to_be_enabled()
            button('刷新状态').click();expect(page.locator('#name')).to_have_value('华东销售助理')
            stage='onboard'
            with page.expect_response(lambda r:r.url.endswith('/onboard'),timeout=105000) as reply:
                button('办理入职').click()
            if reply.value.status!=200:
                code=reply.value.json().get('error','UNKNOWN')
                stage='onboard:'+code if re.fullmatch('[A-Z_0-9]+',code) else 'onboard'
                raise AssertionError()
            expect(status).to_have_text('运行中',timeout=5000)
            stage='chat'
            with ctx.expect_page(timeout=15000) as popup:button('打开负责人对话').click()
            im=popup.value
            im.set_default_timeout(25000)
            stage='room';im.get_by_text('Agent A-sales',exact=True).first.click()
            def ask(text,value):
                nonlocal stage
                stage='composer';im.locator('[aria-label="消息撰写框"],[aria-label="Message composer"]').first.click()
                im.keyboard.insert_text(text)
                stage='send';im.get_by_role('button',name=re.compile('^(发送|Send)$')).first.click()
                stage='reply'
                try:expect(im.get_by_text(value,exact=False).first).to_be_visible(timeout=50000)
                except Exception:
                    body=im.locator('body').inner_text()
                    import sqlite3
                    with sqlite3.connect(work.parent/'requests.sqlite') as db:
                        stage+=':claims='+str(db.execute('select count(*) from claims').fetchone()[0])
                    stage+=':output='+str((work/'result.txt').exists())+':'+','.join(s for s in ['执行失败','未执行','执行成功','暂时','超时','稍后','无法'] if s in body)
                    raise
            import os
            work=Path(os.environ.get('QA_RESIDENT_PATH','.de-local/resident'))/'employee/files'
            assert work.is_dir() and not list(work.iterdir())
            ask('能帮我获取百度热搜吗？','百度热搜榜')
            body=im.locator('body').inner_text()
            assert 'top.baidu.com' in body and '10.' in body
            stage='audit';button('刷新状态').click()
            expect(page.locator('#tools')).to_contain_text('fetch · 成功')
            expect(page.locator('#messages')).to_have_text('1')
            expect(page.locator('#current-model')).to_contain_text('qwen2.5:1.5b')
            for name,label in [('暂停','已暂停'),('恢复运行','运行中')]:
                stage=name;button(name).click();expect(status).to_have_text(label,timeout=50000)
            stage='restart';button('重启').click();expect(page.get_by_text('重启请求已完成。',exact=True)).to_be_visible(timeout=65000)
            stage='retire';button('办理离职').click();button('确认离职').click();expect(status).to_have_text('已离职',timeout=75000)
            stage='history';expect(button('查看对话历史')).to_be_visible()
            chrome.close()
            stage='pass'
    except Exception as exc:
        print(json.dumps(dict(stage=stage,error=type(exc).__name__,codes=codes)),flush=True);return 2
    print(json.dumps(dict(stage=stage,codes=codes,rank10=True,fetch=True,model='local')),flush=True);return 0


def run():
    from start import Session
    evidence=Path(__file__).parent/'evidence'/secrets.token_hex(8);evidence.mkdir(parents=True)
    with tempfile.TemporaryDirectory(dir=evidence) as tmp:
        folder=Path(tmp)/'trial';report={}
        try:
            with Session(folder) as app:
                p=subprocess.run(['uv','run','--offline','--no-project','--with','playwright==1.66.0','python','-IB','-X','utf8',__file__,'browser'],env=dict(__import__('os').environ,QA_RESIDENT_PATH=str(folder)),input=app.start_admin()+'\n',text=True,capture_output=True,timeout=245)
                report=json.loads(p.stdout);print(evidence.name,report,flush=True)
                assert p.returncode==0 and app.directory.record()['status']=='retired'
                assert not (folder/'employee').exists()
            facts=app.host.rec['private'];h=facts['native']
            assert h['sql']==h['member'] and len(h['sql'])==4
            assert all(a['author']=='A-backup' and b['author']=='A-sales' and b['quote']==a['id'] for a,b in zip(h['sql'][::2],h['sql'][1::2]))
            assert facts['worker_gone'] and facts['retired_in_session']['device_status']==401
            report.update(sql=h['sql'],retired=facts['retired_in_session'])
        finally:
            if (folder/'instance').exists():
                nonce=(folder/'instance').read_text().strip();assert re.fullmatch('[a-f0-9]{16}',nonce)
                report['nonce']=nonce
                subprocess.run(['wsl.exe','-d','Ubuntu-22.04','-u','root','--exec','/usr/bin/python3','-IB','-c',
                    "from pathlib import Path;import shutil,sys;p=Path('/var/lib/weyai-resident')/sys.argv[1];assert p.resolve()==p and not (p/'im/pg/postmaster.pid').exists();shutil.rmtree(p) if p.exists() else None;assert not p.exists()",nonce],check=True)
            (evidence/'result.json').write_text(json.dumps(report),encoding='utf8')

if __name__=='__main__':
    if len(sys.argv)>1:sys.exit(browser())
    run()