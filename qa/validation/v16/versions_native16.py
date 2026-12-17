import json,time,sys
from types import SimpleNamespace
from resident_e2e import Trial,ROOT,sales_model,check
SKILL='skill:sales-handoff@1.0.0'
class Events(list):
    model='qwen3:4b'
    def observe(self,event,packet):
        for choice in packet.get('choices',[]):
            delta=choice.get('delta',{});text=event.get('suffix','')+(delta.get('content') or '')
            event['suffix']=text[-7:];event['marker']=event.get('marker',False) or '</think>' in text
            if delta.get('tool_calls'):event['tool']=True
            if choice.get('finish_reason'):print('finish',choice['finish_reason'],event['marker'],event.get('tool',False),flush=True)
        if packet.get('usage'):print('usage',packet['usage']['completion_tokens'],flush=True)

class Sales(Trial):
    def run(self):
        self.stage='boot';self.env['DE_LOCAL_MODELS']=Events.model;self.report.update(model=Events.model,digest=None);self.up();self.admin=self.env['DE_BOOTSTRAP_TOKEN'];self.admin=self.api('createTenant',name='Skills',adminName='Admin')['token']
        dep=self.api('createDepartment',name='Ops')['id'];self.member=self.api('createMember',department=dep,name='QA')['token']
        owner=self.api('me')['member']
        key=self.api('onboard',name='Lin',role='Sales',owner=owner,plugins=[SKILL],limit=24,modelName=Events.model)['id']
        v2='skill:sales-handoff@1.1.0'
        self.api('switchSkill',id=key,revision=0,skill=v2,status=403)
        self.record('running_denied',self.api('inspect',id=key)['plugins']==[SKILL])
        for revision,target,marker in [(0,v2,'SH-16-B'),(1,SKILL,'SH-16-A'),(2,'','')]:
            self.stage=label=['upgrade','rollback','disable'][revision]
            self.api('pause',id=key)
            self.api('switchSkill',id=key,revision=revision,skill='tool-bash',status=400)
            change=dict(id=key,revision=revision,skill=target)
            from playwright.sync_api import sync_playwright
            with sync_playwright() as pw:
                browser=pw.chromium.launch(channel='chrome',args=['--disable-background-networking'])
                page=browser.new_page();base='http://127.0.0.1:'+str(self.ports['server'])
                page.route('**/*',lambda r:r.continue_() if r.request.url.startswith(base+'/') else r.abort())
                page.on('dialog',lambda d:d.accept());page.set_default_timeout(10000)
                page.goto(base);page.locator('#auth input').fill(self.admin);page.locator('#auth button').click()
                page.locator('select[aria-label="Lin 销售交接技能"]').select_option(target)
                with page.expect_response('**/api/switchSkill') as response:
                    page.get_by_text('应用技能版本',exact=True).click()
                self.record(label+'_ui',response.value.status==200 and response.value.json()['skillRevision']==revision+1)
                browser.close()
            self.api('switchSkill',**change,status=400)
            if not revision:
                self.compose('down');self.up()
            s=self.api('inspect',id=key);self.record(label+'_paused',s['status']=='paused' and s['skillRevision']==revision+1 and s['plugins']==([target] if target else []))
            self.api('resume',id=key);start=len(self.events)
            text='请先调用 skill 工具，参数 name 为 sales-handoff。按此技能整理交接：旭阳有意采购十台，尚未签约。回复须包含规范编号。' if target else '请只回复收到。'
            origin=self.api('send',employee=key,text=text)['id']
            for _ in range(190):
                posts=[r for r in self.api('history',employee=key)['rows'] if r.get('quote')==origin and r['author']==key]
                if posts:break
                time.sleep(1)
            calls=self.events[start:];self.report['turns'].append(dict(stage=label,posts=posts))
            self.record(label+'_tools',bool(calls) and all(e['toolnames']==(['skill'] if target else []) for e in calls))
            self.record(label+'_fresh',bool(calls) and 'SH-16-' not in str(calls[0]))
            if target:self.record(label+'_result',any(m['role']=='tool' and marker in str(m) for e in calls for m in e['messages']))
            else:self.record('disabled_hidden','sales-handoff' not in str(calls))
            self.record(label+'_reply',len(posts)==1 and (marker or '收到') in posts[0]['body'])
            if target:
                import re
                answer=posts[0]['body'] if posts else ''
                self.record(label+'_facts','旭阳' in answer and ('十台' in answer or '10台' in answer) and not re.search(r'[0-9一二三四五六七八九十]+\s*(小时|天内|日内|工作日)|明天|本周',answer) and (marker!='SH-16-B' or '风险提示' in answer and '成交额' in answer))
            self.record(label+'_meter',self.api('inspect',id=key)['used']==len(self.events))
        check(self.api('retire',id=key)['status']=='retired','departure')

if __name__=='__main__':
    t=Sales(SimpleNamespace(server='weyai-de16-server:versionsqa',worker='weyai-de16-worker:versionsqa',im='weyai-de16-im:offline-fd0ee13ce06c9447'));path=ROOT/'dist/dsh16'/('versions-'+t.project+'.json');print(path,flush=True)
    t.events=Events()
    try:t.execute()
    finally:path.write_text(json.dumps(t.report,ensure_ascii=False,indent=2),encoding='utf8')
    sys.exit(not t.report['passed'])