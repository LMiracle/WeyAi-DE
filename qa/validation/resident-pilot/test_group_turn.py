import hashlib,json,os,sys,tempfile,time,unittest,uuid
from contextlib import ExitStack
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parent))
from test_turn_host import DEFAULT,Peer,TurnHost,revision_digest

class ThreeSeats(unittest.TestCase):
    def setUp(self):
        from group_turn import GroupTurn
        stack=ExitStack();self.addCleanup(stack.close)
        tmp=Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.names={'A-sales':('小陈','销售'),'A-finance':('小林','财务'),'A-sales2':('小王','销售')}
        config=dict(orgId='A',groupId='room1',contactId='A-finance',employees=[dict(id=k,aliases=list(v)) for k,v in self.names.items()])
        raw=json.dumps(dict(format='de-group-routing/1',revision=1,tenant='org',mode='mentions_and_aliases',config=config),ensure_ascii=False).encode()
        self.hosts={};self.clients={};self.calls=[]
        for key,(name,role) in self.names.items():
            folder=tmp/key/'employee';folder.mkdir(parents=True)
            p=DEFAULT|dict(name=name,role=role,model='local',limit=100,agent='负责'+role+'工作',memory='私聊备注'+name)
            h=stack.enter_context(TurnHost(Peer(),folder,dict(profile=p,digest=revision_digest(p))))
            h.resume(time.time()+240);self.hosts[key]=h
            if self._testMethodName!='test_local':
                h.bridge._infer=lambda mid,rows,k=key:self.calls.append((k,mid,rows)) or '收到'
            scope=dict(employee=key,workspace='A',tenant='org',group='room1',revision=1,digest=hashlib.sha256(raw).hexdigest())
            self.clients[key]=GroupTurn(h,raw,scope,'pc-'+key,'bind-'+key)
    def page(self,k,text,mid='m-one'):
        return dict(employee=k,workspace='A',group='room1',computer='pc-'+k,assignment='bind-'+k,next=1,
                    message=dict(id=mid,sequence=1,author='A-backup',body=text,agents=list(self.names)),
                    basis=dict(clock=str(uuid.uuid4()),roster=str(uuid.uuid4()),tail=1))
    def deliver(self,text,mid='m-one'):
        replies={}
        for k,client in self.clients.items():
            page=self.page(k,text,mid);reply=client.prepare(page)
            if reply:
                self.assertEqual((reply['root'],reply['messageVersion'],reply['memberVersion']),(mid,page['basis']['clock'],page['basis']['roster']))
                replies[k]=reply['text']
        return replies
    def test_select_and_joint(self):
        self.assertEqual(self.deliver('小王，请说明跟进安排'),{'A-sales2':'收到'})
        self.assertFalse(self.deliver('小王，请说明跟进安排'))
        self.assertEqual(self.deliver('@A-sales 请列明天计划；财务，请说明月结时间','m-two'),{'A-sales':'收到','A-finance':'收到'})
        self.assertEqual([x[2][-1]['content'] for x in self.calls],['请说明跟进安排','请列明天计划','请说明月结时间'])
        for _,_,rows in self.calls:self.assertNotIn('私聊备注',str(rows))
        self.assertEqual([h.bridge.used() for h in self.hosts.values()],[1,1,1])
    def test_ambiguity(self):
        self.assertEqual(set(self.deliver('销售，请确认交期')),{'A-finance'})
        self.assertFalse(self.deliver('销售，请确认交期'))
        self.assertFalse(self.deliver('今天和销售聊过了','m-two'))
        self.assertFalse(self.calls)
    def test_reject(self):
        k='A-sales';client=self.clients[k]
        for where in ('employee','computer','assignment','group','workspace'):
            page=self.page(k,'@A-sales 介绍一下自己');page[where]='wrong'
            with self.assertRaises(ValueError):client.prepare(page)
        page=self.page(k,'@A-sales 介绍一下自己');page['basis']['tail']=2
        self.assertIsNone(client.prepare(page))
        page=self.page(k,'@A-sales 介绍一下自己');page['message']['author']='A-sales2'
        self.assertIsNone(client.prepare(page));self.assertFalse(self.calls)
    def test_departure(self):
        k='A-sales';self.clients.pop(k);self.names.pop(k);self.hosts[k].__exit__(None,None,None);self.hosts[k].remove_workspace()
        self.assertFalse(self.deliver('@A-sales 你好'))
        self.assertEqual(self.deliver('小王，请说明计划','m-next'),{'A-sales2':'收到'})
    @unittest.skipUnless(os.getenv('WEY_GROUP_LOCAL')=='1','opt in local inference')
    def test_local(self):
        result=self.deliver('@A-sales 介绍一下你自己；@A-finance 介绍一下你自己')
        self.assertEqual(set(result),{'A-sales','A-finance'})
        for k,text in result.items():self.assertIn(self.names[k][0],text)
        self.assertEqual(self.hosts['A-sales2'].bridge.used(),0)
        print('local',result)
if __name__=='__main__':unittest.main()
