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
            import os
            resumed=os.environ.get('QA_RESUME')=='1'
            docs=dict(soul='简洁中文',agent='负责项目协调',memory='我的上司是MJB。项目代号是青竹七号。',rules='自我介绍只说我是运营员工小林。')
            if not resumed:
                stage='draft';expect(status).to_have_text('草稿')
                expect(page.locator('#limit')).to_have_value('100')
                page.locator('#model').select_option('local')
                page.locator('#name').fill('小林')
                assert page.locator('#skill,#region,input[type=file]').count()==0
                for k,v in dict(docs,role='运营').items():page.locator('#'+k).fill(v)
                stage='save'
                button('保存草稿').click();expect(button('办理入职')).to_be_enabled()
                button('刷新状态').click();expect(page.locator('#name')).to_have_value('小林')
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
                    with __import__('contextlib').closing(sqlite3.connect((work.parent/'requests.sqlite').resolve().as_uri()+'?mode=ro',uri=True)) as db:
                        stage+=':claims='+str(db.execute('select count(*) from claims').fetchone()[0])
                    stage+=':output='+str((work/'result.txt').exists())+':'+','.join(s for s in ['执行失败','未执行','执行成功','暂时','超时','稍后','无法'] if s in body)
                    raise
            import os
            work=Path(os.environ.get('QA_RESIDENT_PATH','.de-local/resident'))/'employee/files'
            assert work.is_dir() and (resumed or not list(work.iterdir()))
            stage='profile'
            for k,v in docs.items():assert (work.parent/'profile'/(k.upper()+'.md')).read_bytes()==v.encode()
            if not resumed:
                import time,urllib.request,urllib.error
                Path('../ready').touch()
                for _ in range(120):
                    if Path('../stopped').exists():break
                    time.sleep(.2)
                assert Path('../stopped').exists()
                try:urllib.request.urlopen(page.url,timeout=2)
                except urllib.error.HTTPError:raise
                except urllib.error.URLError:pass
                else:raise AssertionError('admin active')
                ask('你的上司是谁？','MJB')
                chrome.close();print(json.dumps(dict(stage='saved',adminOffline=True,codes=codes)),flush=True);return 0
            expect(im.get_by_text('MJB',exact=False).first).to_be_visible()
            ask('我们项目的代号是什么？','青竹七号')
            ask('介绍一下你自己。','运营员工小林')
            button('刷新状态').click();expect(page.locator('#messages')).to_have_text('3');im.wait_for_timeout(1700)
            stage='retire';button('办理离职').click()
            with page.expect_response(lambda r:r.url.endswith('/retire'),timeout=95000) as retiring:button('确认离职').click()
            if retiring.value.status!=200:
                reason=retiring.value.json().get('error','UNKNOWN');stage+=':'+str(reason) if re.fullmatch('[A-Z_]+',str(reason)) else ':UNKNOWN'
                raise AssertionError()
            expect(status).to_have_text('已离职',timeout=75000)
            stage='history';expect(button('查看对话历史')).to_be_visible()
            chrome.close()
            stage='pass'
    except Exception as exc:
        diag={}
        diag['resumed']=locals().get('resumed',False)
        print(json.dumps(dict(stage=stage,error=type(exc).__name__,codes=codes,diag=diag)),flush=True);return 2
    print(json.dumps(dict(stage=stage,codes=codes)),flush=True);return 0



if __name__=='__main__':sys.exit(browser())