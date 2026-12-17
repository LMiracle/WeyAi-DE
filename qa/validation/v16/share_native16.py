"""Member explicitly copies one delivered file to a second private DSH workspace."""
import json,base64,hashlib,secrets,sys,time
from resident_e2e import ROOT,sales_model,observer,check
from team_native16 import Team
from clarify_native16 import Events
from playwright.sync_api import sync_playwright

class Share(Team):
    def artifact(self,key,mid,name):
        for _ in range(330):
            rows=[x for x in self.api('history',employee=key)['rows'] if x.get('quote')==mid and x['author']==key]
            if any(x['files'] for x in rows):break
            time.sleep(1)
        self.report['turns'].append(dict(origin=mid,posts=rows))
        msg,=[x for x in rows if x['files']==[name]]
        return msg['id'],self.download(key,msg['id'])

    def download(self,key,mid):
        return base64.b64decode(self.api('download',employee=key,mid=mid,index=0)['data'],validate=True)

    def workspace(self,service,raw):
        cid=self.compose('ps','-q',service)
        return self.docker('exec',cid,'python3','-B','-c',"import pathlib,hashlib,sys;print(any(hashlib.sha256(p.read_bytes()).hexdigest()==sys.argv[1] for p in pathlib.Path('/data/employee/files').rglob('*') if p.is_file() and not p.is_symlink()))",hashlib.sha256(raw).hexdigest())=='True'

    def run(self):
        self.env['DE_LOCAL_MODELS']=Events.model;self.report.update(model=Events.model,digest=None)
        self.up();self.admin=self.env['DE_BOOTSTRAP_TOKEN'];self.admin=self.api('createTenant',name='Share',adminName='Admin')['token']
        dep=self.api('createDepartment',name='Ops')['id'];self.member=self.api('createMember',department=dep,name='QA')['token']
        other=self.api('createMember',department=dep,name='Other')['token'];owner=self.api('me')['member']
        a,b=[self.api('onboard',name=name,role=role,owner=owner,plugins=['tool-fs'],limit=14,modelName=Events.model)['id'] for name,role in [('Lin','销售'),('Xia','财务')]]
        self.compose('stop','server');self.offline()
        self.api('send',status=404,employee=b,text='测试',share=dict(source=a,mid='m-absent',index=0))
        code='RX'+secrets.token_hex(4).upper()
        mid=self.api('send',employee=a,text=f'请在工作区新建 source.txt，文件内容只写一行 {code}，保存并把文件发给我。')['id']
        origin,raw=self.artifact(a,mid,'source.txt');cut=len(self.events)
        self.record('source',raw.decode().strip()==code and self.workspace('worker1',raw))
        grant=dict(source=a,mid=origin,index=0);instruction='请读取本条附件，提取其中的完整编号，在编号前加上 OK-，将处理后的这一行保存为 result.txt 并发给我。不要添加其他文字。'
        self.member,other=other,self.member
        try:
            self.api('send',employee=b,text=instruction,share=grant,status=404)
            self.api('download',employee=a,mid=origin,index=0,status=404)
        finally:self.member=other
        self.api('send',employee=a,text=instruction,share=grant,status=403)
        self.api('send',employee=b,text=instruction,share=dict(grant,mid=mid),status=404)
        self.record('denied',not self.api('history',employee=b)['rows'])
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel='chrome',args=['--disable-background-networking']);p=browser.new_page()
            p.goto('http://127.0.0.1:'+str(self.ports['member']))
            p.locator('#login input').fill(self.member);p.locator('#login button').click();p.locator('#room').select_option(a)
            p.get_by_role('button',name='转交副本').click();p.locator('#target').select_option(b);p.locator('#task').fill(instruction)
            p.locator('#share').screenshot(path=str(path.with_suffix('.png')))
            with p.expect_response('**/member/send') as response:p.locator('#confirm').click()
            check(response.value.ok,'share HTTP '+str(response.value.status));forward=response.value.json()['id']
            p.locator('#share').wait_for(state='hidden');browser.close()
        self.report.update(origin=origin,forward=forward,sha256=hashlib.sha256(raw).hexdigest())
        self.record('copy',forward!=origin and self.download(b,forward)==raw)
        result,out=self.artifact(b,forward,'result.txt');self.offline()
        self.report.update(result=out.decode(),source=raw.decode())
        self.record('computed',out.decode().strip()=='OK-'+code and self.workspace('worker2',raw) and self.workspace('worker2',out))
        self.record('isolated',not self.workspace('worker1',out) and not self.api('history')['rows'])
        def calls(events):return [c['function']['name'] for e in events for m in e['messages'] for c in m.get('tool_calls',[])]
        first,second=calls(self.events[:cut]),calls(self.events[cut:]);self.report.update(first=first,second=second)
        self.record('native','write' in first and 'read' in second and 'write' in second and second.index('read')<second.index('write') and any(code in str(m['content']) for e in self.events[cut:] for m in e['messages'] if m['role']=='tool'))
        self.compose('down');self.up()
        for k,count in [(a,cut),(b,len(self.events)-cut)]:
            state=self.api('inspect',id=k);self.record('meter_'+k,state['used']==count and count>0 and state['tokens']['missing']==0)
        check(self.api('retire',id=a)['status']=='retired','retire')
        self.record('independent',self.download(b,forward)==raw and self.download(b,result)==out and self.workspace('worker2',raw))
        check(self.api('retire',id=b)['status']=='retired','retire')

    def execute(self):
        tags=['weyai-de16-worker:autoqa','weyai-de16-server:pauseqa','weyai-de16-im:shareqa']
        pins={tag:self.docker('image','inspect','-f','{{.Id}}',tag) for tag in tags}
        services={}
        for name in ('worker1','worker2','server','member','im'):
            role='worker' if name.startswith('worker') else 'server' if name=='member' else name
            tag,=[k for k in pins if k.startswith('weyai-de16-'+role+':')]
            check(self.docker('image','inspect','-f','{{.Id}}',tag)==pins[tag],'pin');services[name]=dict(image=pins[tag])
        self.report['images']=pins;self.overlay=json.dumps(dict(services=services))
        self.events=Events()
        with sales_model.local() as local,observer(local,self.events) as url:
            self.env['DE_MODEL_URL']=url
            try:self.run()
            finally:
                self.compose('down','-v');self.record('cleanup',not any(self.docker(*args,'--filter','label=com.docker.compose.project='+self.project) for args in [('ps','-aq'),('volume','ls','-q'),('network','ls','-q')]))
        self.report['passed']=all(self.report['checks'].values())

if __name__=='__main__':
    t=Share(None);path=ROOT/'dist/dsh16'/('share-'+t.project+'.json');print(path,flush=True)
    try:t.execute()
    except Exception as exc:
        t.report['errors'].append([t.stage,type(exc).__name__]);raise
    finally:path.write_text(json.dumps(t.report,ensure_ascii=False,indent=2),encoding='utf8')
    sys.exit(not t.report['passed'])