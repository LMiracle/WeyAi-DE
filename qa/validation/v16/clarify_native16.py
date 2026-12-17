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
        key=self.api('onboard',name='Lin',role='销售',owner=owner,plugins=['tool-fs'],limit=10,modelName=Events.model)['id']
        self.key=key
        def turn(stage,text):
            self.stage=stage;start=len(self.events)
            mid=self.api('send',employee=key,text=text)['id']
            for _ in range(210):
                posts=[r for r in self.api('history',employee=key)['rows'] if r.get('quote')==mid and r['author']==key]
                if any(p['body'] and not p['files'] for p in posts):break
                time.sleep(1)
            self.report['turns'].append(dict(stage=stage,origin=mid,posts=posts))
            print(stage,len(self.events)-start,[r['files'] for r in posts],flush=True)
            return posts,self.events[start:]
        import secrets,base64,hashlib
        order='AX'+secrets.token_hex(3).upper();client='旭阳';name='交接单.md'
        first=f'请把{client}的订单{order}整理成交接单，保存为{name}并发给我。单上必须有客户、订单号和已确认的交付日期，日期不能猜测。'
        self.compose('stop','server');self.offline()
        posts,calls=turn('clarify',first)
        question=posts[0]['body'] if len(posts)==1 else ''
        self.report['request']=first
        self.record('asks_date',any(s in question for s in ('日期','交期','时间')) and any(s in question for s in ('请','？','?','能否')))
        self.record('no_early_delivery',len(posts)==1 and not posts[0]['files'] and len(calls)==1 and not any(m['role']=='tool' for m in calls[0]['messages']))
        check(all(self.report['checks'].values()),'clarification missing')
        old=self.ids['worker1'];self.compose('down');self.up();self.record('rebuilt',old!=self.ids['worker1'])
        self.compose('stop','server');self.offline()
        date='2027-03-'+str(10+secrets.randbelow(18))
        second='确认是'+date+'，请按原要求完成并发送文件。'
        posts,calls=turn('deliver',second);self.offline()
        history=calls[0]['messages'] if calls else []
        self.report['supplement']=second
        self.record('native_context',any(m['role']=='user' and order in str(m) for m in history) and any(m['role']=='assistant' and question in str(m['content']) for m in history) and order not in second)
        self.record('native_write',any(c['function']['name']=='write' for e in calls for m in e['messages'] for c in m.get('tool_calls',[])))
        files=[p for p in posts if p['files']==[name]]
        self.record('one_attachment',len(files)==1 and len(posts)==2 and any(not p['files'] and name in p['body'] for p in posts))
        if files:
            def download():return base64.b64decode(self.api('download',employee=key,mid=files[0]['id'],index=0)['data'],validate=True)
            raw=download();doc=raw.decode('utf8');self.report.update(document=doc,sha256=hashlib.sha256(raw).hexdigest())
            self.record('content',all(s in doc for s in (order,client,date)))
        self.up()  # Re-read dynamic host ports after restarting the control plane.
        state=self.api('inspect',id=key);self.record('usage',state['used']==len(self.events) and state['tokens']['missing']==0)
        check(self.api('retire',id=key)['status']=='retired','retire')
        if files:self.record('retained',download()==raw)

if __name__=='__main__':
    t=Sales(SimpleNamespace(server='weyai-de16-server:skillqa',worker='weyai-de16-worker:askqa',im='weyai-de16-im:offline-fd0ee13ce06c9447'));path=ROOT/'dist/dsh16'/('clarify-'+t.project+'.json');print(path,flush=True)
    t.events=Events()
    try:t.execute()
    finally:path.write_text(json.dumps(t.report,ensure_ascii=False,indent=2),encoding='utf8')
    sys.exit(not t.report['passed'])