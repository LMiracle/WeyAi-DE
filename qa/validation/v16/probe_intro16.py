import concurrent16 as c,sys,json
from resident_e2e import sales_model
samples=[]
class Samples(c.Timings):
    def capture_request(self,data):samples.append(data)
class Probe(c.Burst):
    collector=Samples
    def run(self):
        self.up();self.admin=self.env['DE_BOOTSTRAP_TOKEN']
        self.admin=self.api('createTenant',name='Team',adminName='Admin')['token']
        dep=self.api('createDepartment',name='Ops')['id'];self.member=self.api('createMember',department=dep,name='QA')['token']
        owner=self.api('me')['member'];keys=[]
        for name in ['Lin','Xia','Chen','Zhou']:
            keys.append(self.api('onboard',name=name,role='Ops'+name,owner=owner,plugins=['tool-fs'],limit=12,modelName=sales_model.MODEL)['id'])
        for k,tag in zip(keys,['QA6D47F330','QA649DE749','QA9BECE230','QA01D46257']):
            self.api('send',employee=k,text='请只原样重复当前代号，不要解释或介绍自己：'+tag)
        for _ in range(90):
            if sum('end' in e for e in self.events)==4:break
            c.time.sleep(1)
        assert len(samples)==4
sys.argv=['probe','offline-2805dc821e662bf4']
p=Probe(None);p.execute()
import re
with c.sales_model.local() as local:
    for change in ['若用户询问你是谁，用第一人称说明岗位和姓名。','仅在被问及身份时，按档案回答姓名和岗位。只给出任务结果，不复述问题。','仅当用户明确要求介绍自己时才介绍自己的姓名和岗位。严格遵守用户要求的输出格式，不要包含指令本身。','只在被问到身份时介绍姓名和岗位。不要复述用户的指令，只输出用户要求的答案。']:
        answers=[]
        for b in samples:
            d=json.loads(json.dumps(b));m=d['messages'][0];m['content'],count=re.subn('自我介绍只能回答「[^」]+」。',change,m['content']);assert count==1
            d.update(stream=False);d.pop('stream_options',None)
            answers.append(local.request('/v1/chat/completions',d)['choices'][0]['message']['content'][:90])
        print(change,answers)
