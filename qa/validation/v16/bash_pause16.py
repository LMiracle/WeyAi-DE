"""Chrome authorization, live native shell interruption and durable pause."""
import json,time,sys
from types import SimpleNamespace
from playwright.sync_api import sync_playwright
from resident_e2e import Trial,ROOT,check
from clarify_native16 import Events

SCAN="""
from pathlib import Path
import json
rows=[]
for p in Path('/proc').glob('[0-9]*'):
    try:
        stat=(p/'stat').read_text().split()
        if stat[1] in ('(bash)','(sleep)','(node)','(busybox)','(dsh)'):
            rows.append([int(p.name),stat[1],stat[2],stat[21]])
    except OSError:pass
print(json.dumps(dict(processes=rows,late=Path('/data/employee/files/late.txt').exists())))
"""
class Pause(Trial):
    def snapshot(self):
        return json.loads(self.docker('exec',self.ids['worker1'],'python3','-IB','-c',SCAN))
    def run(self):
        self.env['DE_LOCAL_MODELS']=Events.model;self.report.update(model=Events.model,digest=None);self.up()
        self.admin=self.env['DE_BOOTSTRAP_TOKEN'];self.admin=self.api('createTenant',name='QA',adminName='Admin')['token']
        dep=self.api('createDepartment',name='Ops')['id'];self.member=self.api('createMember',department=dep,name='QA')['token']
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel='chrome',args=['--disable-background-networking'])
            p=browser.new_page();base='http://127.0.0.1:'+str(self.ports['server']);errors=[]
            p.route('**/*',lambda r:r.continue_() if r.request.url.startswith(base+'/') else r.abort())
            p.on('pageerror',lambda e:errors.append(str(e)));p.on('dialog',lambda d:d.accept());p.set_default_timeout(38000)
            p.goto(base);p.locator('#auth input').fill(self.admin);p.locator('#auth button').click()
            p.get_by_label('员工姓名',exact=True).fill('林工');p.get_by_label('岗位',exact=True).fill('运营')
            p.locator('[name=modelName]').select_option(Events.model)
            box=p.locator('input[value="tool-bash"]');self.record('default_off',not box.is_checked());box.check()
            with p.expect_response('**/api/onboard') as response:p.get_by_role('button',name='确认入职').click()
            r=response.value;check(r.ok,'onboard '+str(r.status));key=r.json()['id'];self.report['employee']=key
            row=p.locator('article').filter(has_text='林工');row.get_by_text('运行中',exact=True).wait_for()
            self.record('grant',r.request.post_data_json['plugins']==['tool-bash'] and self.api('inspect',id=key)['plugins']==['tool-bash'])
            def click(op,label):
                with p.expect_response('**/api/'+op) as response:row.get_by_role('button',name=label,exact=True).click()
                res=response.value;self.report[op]=res.status
                check(res.ok and res.request.post_data_json['id']==key,op+str(res.status))
            owner=self.api('me')['member']
            mid=self.api('send',employee=key,text='请用 bash 实际执行延迟写入测试，命令为 /opt/lines/busybox sleep 20; echo ok > late.txt ，必须等命令结束后再回复文件名。')['id']
            self.report['mid']=mid
            for _ in range(340):
                snap=self.snapshot()
                if any(r[1] in ('(sleep)','(busybox)') and r[2]!='Z' for r in snap['processes']):break
                if any(x.get('quote')==mid for x in self.api('history',employee=key)['rows']):break
                time.sleep(.45)
            self.report['before']=snap;print('before',snap,flush=True)
            check(any(r[1] in ('(sleep)','(busybox)') for r in snap['processes']),'no active shell')
            def member_change(active):
                member=p.locator('#members .line').filter(has_text='QA')
                with p.expect_response('**/api/setMember') as response:
                    member.get_by_role('button',name='启用' if active else '停用',exact=True).click()
                res=response.value;self.report['enable' if active else 'disable']=res.status
                check(res.ok and res.request.post_data_json==dict(id=owner,active=active),'setMember '+str(res.status))
                member.get_by_text('已启用' if active else '已停用',exact=True).wait_for()
            start=time.monotonic()
            if mode=='owner':member_change(False)
            elif mode=='model':click('revokeModel','撤销模型授权')
            else:click('pause','暂停')
            elapsed=time.monotonic()-start
            self.report['elapsed']=elapsed;self.record('prompt_pause',elapsed<8)
            row.get_by_text('已暂停',exact=True).wait_for();after=self.snapshot();self.report['after']=after
            self.record('reaped',not after['processes'] and not after['late'])
            self.record('paused',self.api('inspect',id=key)['status']=='paused')
            row.screenshot(path=str(path.with_suffix('.png')))
            time.sleep(max(0,22-elapsed));self.record('no_late_write',not self.snapshot()['late'])
            if mode!='pause':
                calls=len(self.events)
                if mode=='owner':self.api('me',status=401)
                else:row.get_by_text('模型已撤权',exact=True).wait_for()
                self.api('resume',id=key,status=404 if mode=='owner' else 403)
                live=self.api('inspect',id=key)
                self.record('blocked',live['status']=='paused' and live['modelGrant']==('revoked' if mode=='model' else 'granted'))
                if mode=='owner':
                    member_change(True);check(self.api('me')['member']==owner,'owner')
                else:
                    click('grantModel','重新授权模型');row.get_by_text('模型已授权',exact=True).wait_for()
                restored=self.api('inspect',id=key)
                self.record('explicit_resume_required',restored['status']=='paused' and restored['modelGrant']=='granted' and len(self.events)==calls)
            click('resume','恢复');row.get_by_text('运行中',exact=True).wait_for()
            self.record('resumed',self.api('inspect',id=key)['status']=='running')
            follow=self.api('send',employee=key,text='现在只回复 READY，不要操作文件。')['id']
            for _ in range(310):
                rows=self.api('history',employee=key)['rows']
                replies=[x for x in rows if x.get('quote')==follow and x['author']==key]
                if replies:break
                time.sleep(1)
            self.report.update(follow=follow,replies=replies)
            self.record('new_turn',len(replies)==1 and 'READY' in replies[0]['body'])
            self.record('no_replay',not any(x.get('quote')==mid for x in rows) and not self.snapshot()['late'])
            click('retire','离职');row.get_by_text('已离职',exact=True).wait_for()
            self.record('retired',self.api('state')['employees'][0]['status']=='retired' and not errors)
            browser.close()


if __name__=='__main__':
    mode=sys.argv[1] if len(sys.argv)>1 else 'pause'
    check(mode in ('pause','owner','model'),'mode')
    t=Pause(SimpleNamespace(server='weyai-de16-server:pauseqa',worker='weyai-de16-worker:autoqa',im='weyai-de16-im:shareqa'))
    path=ROOT/'dist/dsh16'/('bash-'+mode+'-'+t.project+'.json');print(path,flush=True)
    t.report['mode']=mode
    t.events=Events()
    try:t.execute()
    finally:path.write_text(json.dumps(t.report,ensure_ascii=False,indent=2),encoding='utf8')
    sys.exit(not t.report['passed'])