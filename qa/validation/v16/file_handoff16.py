"""Real same-root team handoff, no shared private state or bot-to-bot routing."""
import base64,hashlib,json,secrets,time,sys
from resident_e2e import ROOT,sales_model,observer,check
from team_native16 import Team

class Outputs(list):
    def observe(self,event,packet):
        for choice in packet.get('choices',[]):
            event['answer']=event.get('answer','')+(choice.get('delta',{}).get('content') or '')

class Relay(Team):
    def run(self):
        self.up();self.admin=self.env['DE_BOOTSTRAP_TOKEN'];self.admin=self.api('createTenant',name='Team',adminName='Admin')['token']
        dep=self.api('createDepartment',name='Ops')['id'];self.member=self.api('createMember',department=dep,name='QA')['token']
        owner=self.api('me')['member'];self.names={};self.tags={}
        for name,role in [('Lin','Sales'),('Xia','Finance')]:
            key=self.api('onboard',name=name,role=role,owner=owner,plugins=['tool-fs'],limit=12,modelName=sales_model.MODEL,memory='PRIVATE_'+secrets.token_hex(6))['id']
            self.names[key]=name;self.tags[key]=name.upper()+secrets.token_hex(3).upper()
        a,b=self.names;self.compose('stop','server');self.offline()
        tag='ZX'+secrets.token_hex(3).upper()
        prompt=f'文件接力：@Lin 请只回复订单编号{tag}；@Xia 提取前一位的订单编号，严格按格式回复：复核通过-编号。请将编号替换成实际值。'
        mid=self.api('send',text=prompt)['id'];self.report.update(mid=mid,prompt=prompt,actors=self.names)
        for _ in range(145):
            rows=self.api('history')['rows'];posts=[r for r in rows if r.get('quote')==mid]
            if len(posts)>=2:break
            time.sleep(1)
        self.offline();self.report['turns'].append(dict(origin=mid,posts=posts))
        self.record('ordered',[r['author'] for r in posts]==[a,b])
        self.record('joined',len(posts)==2 and posts[0]['files']==['handoff.txt'] and tag not in posts[0]['body'] and tag in posts[1]['body'] and '复核通过' in posts[1]['body'])
        def download():
            res=self.api('download',mid=posts[0]['id'],index=0)
            check(res['name']=='handoff.txt','filename')
            return base64.b64decode(res['data'],validate=True)
        raw=download() if posts and posts[0]['files'] else b''
        self.report.update(file=raw.decode(),sha256=hashlib.sha256(raw).hexdigest())
        self.record('bytes',bool(raw) and tag.encode() in raw and self.events[0].get('answer','').strip().encode()==raw)
        self.record('two_calls',len(self.events)==2)
        self.record('no_private',all('PRIVATE_' not in str(e['messages']) and not e['toolnames'] for e in self.events))
        if len(self.events)==2:
            second=next((str(m['content']) for m in self.events[1]['messages'] if m['role']=='user' and '群成员要求' in str(m['content'])),'')
            self.report['answers']=[e.get('answer','') for e in self.events]
            self.report['second_input']=second
            self.record('actual_result',bool(raw) and raw.decode() in second and 'handoff.txt' in second and '请只回复订单编号' not in second)
        self.up()
        self.report['live']=[self.api('inspect',id=k).get('errorCode') for k in (a,b)]
        self.compose('down');self.up()
        for k in (a,b):
            state=self.api('inspect',id=k)
            self.report[self.names[k]]=dict(used=state['used'],tokens=state['tokens'],status=state['status'],error=state.get('errorCode'))
            self.record(self.names[k]+'_meter',state['used']==1 and state['tokens']['missing']==0)
        self.record('durable',self.api('history')['rows']==rows and len(self.events)==2 and bool(raw) and download()==raw)
        for k in (a,b):check(self.api('retire',id=k)['status']=='retired','retire')
        self.record('retained',bool(raw) and download()==raw)

    def execute(self):
        tags=['weyai-de16-worker:fileqa','weyai-de16-server:pauseqa','weyai-de16-im:fileqa']
        pins={tag:self.docker('image','inspect','-f','{{.Id}}',tag) for tag in tags}
        services={}
        for name in ('worker1','worker2','server','member','im'):
            role='worker' if name.startswith('worker') else 'server' if name=='member' else name
            tag,=[k for k in pins if k.startswith('weyai-de16-'+role+':')]
            check(self.docker('image','inspect','-f','{{.Id}}',tag)==pins[tag],'pin');services[name]=dict(image=pins[tag])
        self.report['images']=pins;self.overlay=json.dumps(dict(services=services))
        self.events=Outputs()
        with sales_model.local() as local,observer(local,self.events) as url:
            self.env['DE_MODEL_URL']=url
            try:self.run()
            finally:
                self.compose('down','-v');self.record('cleanup',not any(self.docker(*args,'--filter','label=com.docker.compose.project='+self.project) for args in [('ps','-aq'),('volume','ls','-q'),('network','ls','-q')]))
        self.report['passed']=all(self.report['checks'].values())

if __name__=='__main__':
    t=Relay(None);path=ROOT/'dist/dsh16'/('file-handoff-'+t.project+'.json');print(path,flush=True)
    try:t.execute()
    except Exception as exc:
        t.report['errors'].append([t.stage,type(exc).__name__]);raise
    finally:path.write_text(json.dumps(t.report,ensure_ascii=False,indent=2),encoding='utf8')
    sys.exit(not t.report['passed'])