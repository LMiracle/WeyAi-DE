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
            if not resumed:
                stage='draft';expect(status).to_have_text('草稿')
                expect(page.locator('#limit')).to_have_value('100')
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
                    with __import__('contextlib').closing(sqlite3.connect((work.parent/'requests.sqlite').resolve().as_uri()+'?mode=ro',uri=True)) as db:
                        stage+=':claims='+str(db.execute('select count(*) from claims').fetchone()[0])
                    stage+=':output='+str((work/'result.txt').exists())+':'+','.join(s for s in ['执行失败','未执行','执行成功','暂时','超时','稍后','无法'] if s in body)
                    raise
            import os
            work=Path(os.environ.get('QA_RESIDENT_PATH','.de-local/resident'))/'employee/files'
            assert work.is_dir() and (resumed or not list(work.iterdir()))
            from openpyxl import Workbook,load_workbook
            import io,time
            book=Workbook();sheet=book.active;sheet.append(['区域','销售人员','销售额'])
            for row in [('华东','小李',150),('华南','小王',240),('华东','小李',130)]:sheet.append(row)
            stream=io.BytesIO();book.save(stream);raw=stream.getvalue()
            stage='choose'
            wire=[]
            def observe(r):
                if 'upload' in r.url or r.request.method=='POST' and '/messages' in r.url:
                    wire.append(('upload' if 'upload' in r.url else 'send',r.status))
            im.on('response',observe)
            if not resumed:
                im.locator('input[type=file]').first.set_input_files(dict(name='sales.xlsx',mimeType='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',buffer=raw),timeout=9000)
                stage='upload'
                im.wait_for_timeout(1500)
            def send(text):
                im.locator('[aria-label="消息撰写框"],[aria-label="Message composer"]').first.click()
                im.keyboard.insert_text(text);im.get_by_role('button',name=re.compile('^(发送|Send)$')).first.click()
            if not resumed:
                send('请按区域汇总销售额，生成Excel报表发给我。')
                stage='inbox'
            def wait_for(predicate,seconds=155):
                end=time.monotonic()+seconds
                while not predicate():
                    if time.monotonic()>end:raise AssertionError('TIME')
                    im.wait_for_timeout(450)
            if not resumed:wait_for(lambda:any(f.read_bytes()==raw for f in work.glob('in_*.xlsx')),22)
            def result(count):
                nonlocal stage
                stage='output'+str(count)
                outputs=lambda:[f for f in work.glob('*.xlsx') if not f.name.startswith('in_')]
                wait_for(lambda:len(outputs())>=count)
                output=max(outputs(),key=lambda f:f.stat().st_mtime_ns)
                stage='im'+str(count)
                card=im.get_by_text(output.name,exact=False).last
                expect(card).to_be_visible(timeout=22000)
                stage='download'+str(count)
                with im.expect_download(timeout=12000) as event:card.click()
                stage='verify_bytes'+str(count)
                downloaded=event.value.path().read_bytes();assert downloaded==output.read_bytes()
                stage='verify_rank'+str(count)
                actual=load_workbook(io.BytesIO(downloaded),data_only=True)
                rows=[list(s.values) for s in actual.worksheets]
                assert any(any('华东' in r and 280 in r for r in tab) and any('华南' in r and 240 in r for r in tab) for tab in rows)
                if count==2:assert rows[-1][1:]==[(1,'小李',280),(2,'小王',240)] and len(rows)>=3
                wait_for(lambda:len([w for w in wire if w[0]=='send'])>=1)
                im.wait_for_timeout(2500)
            if not resumed:
                result(1)
                chrome.close();print(json.dumps(dict(stage='saved',codes=codes)),flush=True);return 0
            stage='history-download'
            prior,=work.glob('sum_*.xlsx')
            with im.expect_download(timeout=16000) as again:im.get_by_text(prior.name,exact=False).last.click()
            assert again.value.path().read_bytes()==prior.read_bytes()
            import sqlite3
            with __import__('contextlib').closing(sqlite3.connect((work.parent/'requests.sqlite').resolve().as_uri()+'?mode=ro',uri=True)) as db:
                assert db.execute('select count(*) from outbox where rid is not null').fetchone()[0]==1
                assert db.execute('select count(*) from inbox').fetchone()[0]==1
                assert db.execute('select count(*) from claims').fetchone()[0]==1
            send('再按销售人员汇总销售额并降序排名，保留原有汇总，增加一个工作表，发给我。')
            result(2)
            stage='settled';expect(im.get_by_text('已追加排名表',exact=False).last).to_be_visible(timeout=65000)
            button('刷新状态').click();expect(page.locator('#messages')).to_have_text('2');im.wait_for_timeout(1700)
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
        if 'wire' in locals():
            diag['wire']=wire
            import sqlite3
            try:
                with __import__('contextlib').closing(sqlite3.connect((work.parent/'requests.sqlite').resolve().as_uri()+'?mode=ro',uri=True)) as db:
                    diag['events']=db.execute('select tool,status from events').fetchall()
                    diag['sent']=db.execute('select count(*) from outbox where rid is not null').fetchone()[0]
            except Exception:pass
        print(json.dumps(dict(stage=stage,error=type(exc).__name__,codes=codes,diag=diag)),flush=True);return 2
    print(json.dumps(dict(stage=stage,codes=codes)),flush=True);return 0



if __name__=='__main__':sys.exit(browser())
