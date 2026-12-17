import json,time,sys
from types import SimpleNamespace
from resident_e2e import Trial,ROOT,sales_model,check
SKILL='skill:sales-handoff@1.0.0'
class Events(list):
    model='qwen3:4b'

class Sales(Trial):
    def run(self):
        self.stage='boot';self.env['DE_LOCAL_MODELS']=Events.model;self.report.update(model=Events.model,digest=None);self.up();self.admin=self.env['DE_BOOTSTRAP_TOKEN'];self.admin=self.api('createTenant',name='Skills',adminName='Admin')['token']
        dep=self.api('createDepartment',name='Ops')['id'];self.member=self.api('createMember',department=dep,name='QA')['token']
        owner=self.api('me')['member']
        for name,plugins in [('Lin',[SKILL]),('Xia',[])]:
            self.stage=name
            key=self.api('onboard',name=name,role='Sales',owner=owner,plugins=plugins,limit=8,modelName=Events.model)['id']
            self.record(name+'_assigned',self.api('inspect',id=key)['plugins']==plugins)
            start=len(self.events)
            text='请先调用 skill 工具，参数 name 为 sales-handoff。按此技能整理交接：旭阳有意采购十台，尚未签约。回复须包含规范编号。' if plugins else '请只回复收到。'
            origin=self.api('send',employee=key,text=text)['id']
            for _ in range(190):
                posts=[r for r in self.api('history',employee=key)['rows'] if r.get('quote')==origin and r['author']==key]
                if posts:break
                time.sleep(1)
            calls=self.events[start:];print(name,len(calls),[e['toolnames'] for e in calls],flush=True)
            self.record(name+'_tools',bool(calls) and all(e['toolnames']==(['skill'] if plugins else []) for e in calls))
            self.record(name+'_reply',len(posts)==1)
            if plugins:
                self.record('native_body',len(calls)>1 and 'SH-16-A' not in str(calls[0]) and any(m['role']=='tool' and 'SH-16-A' in str(m) for e in calls for m in e['messages']))
                self.record('handoff',bool(posts) and all(s in posts[0]['body'] for s in ('SH-16-A','旭阳','待核实')))
            else:self.record('no_skill',bool(calls) and 'sales-handoff' not in str(calls))
            self.report['turns'].append(dict(name=name,posts=posts))
            self.record(name+'_meter',self.api('inspect',id=key)['used']==len(calls))
            check(self.api('retire',id=key)['status']=='retired','departure')

if __name__=='__main__':
    t=Sales(SimpleNamespace(server='weyai-de16-server:skillqa',worker='weyai-de16-worker:skillqa',im='weyai-de16-im:offline-fd0ee13ce06c9447'));path=ROOT/'dist/dsh16'/('skill-'+t.project+'.json');print(path,flush=True)
    t.events=Events()
    try:t.execute()
    finally:path.write_text(json.dumps(t.report,ensure_ascii=False,indent=2),encoding='utf8')
    sys.exit(not t.report['passed'])
