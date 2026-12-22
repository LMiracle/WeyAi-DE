"""Local HTTP protocol fixtures only; not a Cumora/Ollama integration test."""
import base64
import json
import hashlib
import sys
import tempfile
import threading
import time
import unittest
import uuid
from contextlib import closing
from typing import Any
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'de-client/enterprise16'))
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'de-client/runtime16'))
from worker16 import Worker, server

KEY = 'test-internal-worker-key'


class Fixture(BaseHTTPRequestHandler):
    server: Any
    def log_message(self, format, *args): pass

    def do_GET(self):
        f = self.server
        assert self.headers['Authorization'] == 'Bearer runtime-secret'
        assert self.headers['X-Company-Id'] == 'workspace'
        if self.path.startswith('/runtime/de-incoming/'):
            self.send(f.fetch(self.path));return
        assert self.path.startswith('/runtime/de-group-events-v2/'+f.boot['group']+'/')
        data = {k: f.boot[k] for k in ('workspace','employee','computer','assignment','group')}
        data.update(next=len(f.events))
        if not self.path.endswith('/tail'):
            index = int(self.path.split('/')[-1])
            data.update(message=f.events[index], next=index+1,
                        basis=dict(clock=str(uuid.uuid4()), roster=str(uuid.uuid4()), tail=index+1))
        self.send(data)

    def send(self, data):
        self.send_response(200); self.end_headers(); self.wfile.write(json.dumps(data).encode())

    def do_POST(self):
        f = self.server
        data = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        if self.path == '/api/chat':
            assert not self.headers.get('Authorization') and data['stream'] is False
            f.calls.append(data)
            self.send(dict(model=data['model'],message=dict(content=f.answers.pop(0) if hasattr(f,'answers') else getattr(f,'answer','结果')), done=True, **getattr(f,'counts',{}))); return
        assert self.headers['Authorization'] == 'Bearer runtime-secret'
        assert self.headers['X-Company-Id'] == 'workspace'
        if self.path == '/runtime/de-work':
            self.send(dict(ok=True));return
        if self.path == '/runtime/cli':
            args = data['argv']
            if args == ['messages','direct','--json']:
                self.send(dict(ok=True,exitCode=0,text=json.dumps(f.rows))); return
            assert args[:3] == ['reply','direct','--quote'] and args[4] == '--'
            room, mid = 'direct', args[3]
            f.rows.append(dict(id='m-out',sequence=len(f.rows)+1,author_id='A-e',body=args[5],quoted_message_id=mid))
        else:
            assert self.path == '/runtime/de-group-reply'
            room, mid = data['room'], data['root']; f.posts.append(data)
        self.send(dict(ok=True,exitCode=0,sideEffects=[dict(companyId='workspace',messageId='m-out',
                       authorId='A-e',conversationId=room,quotedMessageId=mid)]))


def start(s):
    t = threading.Thread(target=s.serve_forever,daemon=True); t.start()
    return t


class Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        f: Any = ThreadingHTTPServer(('127.0.0.1',0), Fixture)
        self.f = f
        self.addCleanup(f.server_close); self.addCleanup(f.shutdown); start(f)
        f.calls=[]; f.events=[]; f.posts=[]; f.rows=[]
        url = 'http://127.0.0.1:'+str(f.server_port)
        self.env=dict(DE_IM_URL=url,DE_MODEL_URL=url,DE_INTERNAL_TOKEN=KEY)
        f.boot=dict(tenant='t1',employee='A-e',workspace='workspace',group='group',direct='direct',
                    owner='A-owner',computer='c1',assignment='a1',token='runtime-secret',expires=time.time()+3600,
                    profile=dict(name='小陈',role='财务',limit=2,memory='dm-private'),
                    employees=[dict(id='A-e',name='小陈',role='财务')],contact='A-e')
        self.boot=f.boot.copy()
        self.open(); self.addCleanup(self.close)

    def test_node_busy_pause_never_executes_late(self):
        self.w.node_id='fixture';self.cmd('activate',**self.boot)
        result=[]
        def pause():
            try:result.append(self.cmd('pause')['status'])
            except ValueError as err:result.append(str(err))
        with self.w.lock:
            t=threading.Thread(target=pause);t.start();t.join(1)
            busy=result.copy()
        t.join(3);self.assertEqual(busy,['SLOT_BUSY']);self.assertEqual(self.cmd('state')['status'],'running')
        self.assertEqual(self.cmd('pause')['status'],'paused')
    def open(self): self.w = Worker(self.root,self.env)
    def close(self): self.w.close()
    def cmd(self, op, **body): return self.w.command(op,body)

    def test_private_kb_dispatch(self):
        from unittest.mock import patch
        self.cmd('activate',**self.boot)
        self.f.rows.append(dict(id='m-kb',sequence=1,author_id='A-owner',kind='text',body='查知识库：设备复位'))
        with patch('knowledge26.lookup',return_value='企业知识库摘录：QA') as lookup:
            self.w.tick();lookup.assert_called_once()
            self.assertEqual(lookup.call_args.args[1:3],('t1','A-e'))
            self.assertEqual(lookup.call_args.args[-1],'设备复位')
        self.assertEqual(self.f.rows[-1]['body'],'企业知识库摘录：QA')
        self.assertEqual(self.f.calls,[])
        self.f.rows.append(dict(id='m-next',sequence=3,author_id='A-owner',kind='text',body='你好'))
        self.w.direct.next_poll=0
        with patch.object(self.w.host,'respond',return_value={'text':'收到'}) as respond:
            self.w.tick();self.assertNotIn('企业知识库摘录',str(respond.call_args))

    def test_recovery_checkpoint(self):
        self.cmd('activate',**self.boot)
        self.cmd('pause')
        live=self.cmd('state')
        self.assertEqual(live['recoveryCheckpoint'],dict(schema=1,directCursor=0,groupCursor=0,claims=0,missing=0))
        self.assertNotIn(self.boot['token'],json.dumps(live))
        self.close();self.open()
        self.assertEqual(self.cmd('state')['recoveryCheckpoint'],live['recoveryCheckpoint'])

    def test_transfer_keeps_backlog(self):
        from unittest.mock import patch
        self.close();self.env['DE_NODE_ID']='nodeB';self.open()
        boot=dict(self.boot,expires=None,renewalKey='a'*64,nativeOwner=self.boot['owner'])
        self.cmd('activate',**boot)
        move={k:boot[k] for k in ('tenant','employee','owner','nativeOwner','workspace','group','direct','computer','token')}
        move.update(previousAssignment='a1',assignment='a2',targetNode='nodeB',requestId='d'*32,renewalKey='b'*64)
        with self.assertRaises(ValueError):self.cmd('takeover',**move)
        self.cmd('pause');self.f.events.append({})
        for field in ('previousAssignment','owner','targetNode','direct'):
            with self.assertRaises(ValueError):self.cmd('takeover',**dict(move,**{field:'unrelated'}))
        with self.assertRaises(ValueError):self.cmd('takeover',**move)
        self.assertEqual(self.w.meta['boot']['assignment'],'a1')
        self.f.boot['assignment']='a2'
        with patch.object(self.w.direct,'skip',side_effect=AssertionError('backlog skipped')):
            r=self.cmd('takeover',**move);self.assertEqual(r['status'],'running')
            self.assertEqual(r['recoveryCheckpoint']['groupCursor'],0)
            self.assertEqual(self.w.peer.turn.binding['assignment'],'a2')
            self.assertEqual(self.cmd('takeover',**move)['status'],'running')
        self.close();self.open();self.assertEqual(self.w.meta['boot']['assignment'],'a2')
        self.cmd('pause')
        with self.assertRaises(ValueError):self.cmd('takeover',**move)
        self.assertEqual(self.cmd('state')['status'],'paused')

    def test_pending_reply_restart(self):
        from unittest.mock import patch
        self.cmd('activate',**self.boot)
        self.f.rows.append(dict(id='m-1',sequence=1,author_id='A-owner',kind='text',body='你好'))
        real=self.w.direct.cli
        def offline(*argv):
            if argv[0]=='reply':raise ConnectionError()
            return real(*argv)
        with patch.object(self.w.host,'respond',return_value={'text':'已保存的答复'}),patch.object(self.w.direct,'cli',side_effect=offline):
            with self.assertRaises(ConnectionError):self.w.tick()
        self.close();self.open()
        with patch.object(self.w.host,'respond',side_effect=AssertionError('double inference')):
            self.w.tick()
        self.assertEqual([r['body'] for r in self.f.rows if r.get('quoted_message_id')=='m-1'],['已保存的答复'])

    def test_sent_before_cursor_restart(self):
        from unittest.mock import patch
        self.cmd('activate',**self.boot)
        self.f.rows.append(dict(id='m-1',sequence=1,author_id='A-owner',kind='text',body='你好'))
        with patch.object(self.w.host,'respond',return_value={'text':'已送达'}),patch.object(self.w.direct,'advance',side_effect=ConnectionError()):
            with self.assertRaises(ConnectionError):self.w.tick()
        self.close();self.open();self.w.tick()
        self.assertEqual(len(self.f.rows),2);self.assertEqual(self.w.direct.cursor,1)

    def test_resident(self):
        from unittest.mock import patch
        self.boot=dict(self.boot,nativeOwner=self.boot['owner'],expires=None,renewalKey='a'*64)
        self.cmd('activate',**self.boot)
        self.close();self.open()
        before=self.w.direct.cursor
        with patch('worker16.time.time',return_value=time.time()+172800):
            self.w.expire();self.w.host._check(self.w.host.generation)
            self.assertTrue(self.cmd('state')['resident'])
        with patch.object(self.w.im,'request',side_effect=ConnectionError()):
            with self.assertRaises(ConnectionError):self.w.renew_runtime()
        original=self.w.im.request
        def renew(path,*a,**kw):
            if path=='/runtime-renew':return {'token':'runtime-secret'}
            return original(path,*a,**kw)
        with patch.object(self.w.im,'request',side_effect=renew):self.w.renew_runtime()
        self.assertEqual(self.w.direct.cursor,before)
        self.cmd('pause')
        with self.assertRaises(ValueError):self.w.renew_runtime()
        self.assertEqual(self.cmd('state')['status'],'paused')

    def test_runtime_refresh(self):
        from unittest.mock import patch
        self.boot.update(nativeOwner=self.boot['owner'])
        self.cmd('activate',**self.boot)
        binding={k:self.boot[k] for k in ('tenant','employee','owner','workspace','nativeOwner','group','direct','computer','assignment','token')}
        self.w.host.pause(); self.w.save(status='fault',runtimeFault=True)
        self.close(); self.open()
        self.assertTrue(self.cmd('state')['runtimeRefreshDue'])
        with self.assertRaises(ValueError):self.cmd('refreshRuntime',**dict(binding,assignment='other'))
        with patch.object(self.w.direct,'skip',side_effect=AssertionError('lost backlog')):
            self.assertEqual(self.cmd('refreshRuntime',**binding)['status'],'running')
        self.assertEqual(self.w.meta['boot']['expires'],self.boot['expires'])
        self.cmd('pause')
        with self.assertRaises(ValueError):self.cmd('refreshRuntime',**binding)

    def test_rotate_key(self):
        self.close()
        first=self.root/'primary';second=self.root/'standby'
        first.write_text('test-primary');second.write_text('test-primary')
        self.env.update(DE_MODEL_REMOTE_TENANT='t1',DE_MODEL_REMOTE_NAME='qa-chat',DE_MODEL_REMOTE_KEY_FILE=str(first),
                        DE_MODEL_STANDBY_FILE=str(second),DE_MODEL_REMOTE_URL='https://provider.test/v1',DE_ALLOW_EXTERNAL_MODEL='https://provider.test/v1')
        self.open();self.cmd('activate',**dict(self.boot,modelName='openai/qa-chat'))
        args=dict(employee='A-e',tenant='t1',revision=0)
        with self.assertRaisesRegex(ValueError,'ROTATION_STATE'):self.cmd('rotateKey',**args)
        self.cmd('pause')
        with self.assertRaisesRegex(ValueError,'KEY_UNCHANGED'):self.cmd('rotateKey',**args)
        second.write_text('test-alternate')
        with self.assertRaisesRegex(ValueError,'ROTATION_STATE'):self.cmd('rotateKey',**dict(args,tenant='t2'))
        self.assertEqual(self.cmd('rotateKey',**args)['keyRevision'],1)
        with self.assertRaisesRegex(ValueError,'ROTATION_STATE'):self.cmd('rotateKey',**args)
        self.assertNotIn('test-alternate',self.w.control.read_text())
        self.close();self.open()
        self.assertEqual(self.w.model.headers['Authorization'],'Bearer test-alternate')
        self.assertEqual(self.cmd('state')['status'],'paused')
        self.cmd('rotateKey',**dict(args,revision=1))
        self.assertEqual(self.w.model.headers['Authorization'],'Bearer test-primary')
        self.close();first.write_text('unexpected-secret')
        with self.assertRaisesRegex(ValueError,'KEY_DRIFT'):self.open()

    def test_external_scoped(self):
        self.close()
        secret=self.root/'test.key';secret.write_text('dummy-internal-key')
        self.env.update(DE_MODEL_REMOTE_TENANT='t1',DE_MODEL_REMOTE_NAME='qa-chat',DE_MODEL_REMOTE_KEY_FILE=str(secret),
                        DE_MODEL_REMOTE_URL='https://provider.test/v1',DE_ALLOW_EXTERNAL_MODEL='https://provider.test/v1')
        self.open()
        for model in ({},{'modelName':'qwen2.5:1.5b'}):
            with self.assertRaisesRegex(ValueError,'MODEL_DENIED'):
                self.cmd('activate',**dict(self.boot,tenant='t2',**model))
        boot=dict(self.boot,modelName='openai/qa-chat')
        with self.assertRaisesRegex(ValueError,'MODEL_DENIED'):self.cmd('activate',**dict(boot,tenant='t2'))
        self.cmd('activate',**boot)
        calls=[]
        def send(path,body,headers,timeout):
            self.assertEqual(path,'/chat/completions')
            self.assertEqual(headers['Authorization'],'Bearer dummy-internal-key')
            calls.append(json.loads(body))
            return dict(model='qa-chat',choices=[dict(message=dict(content='结果'))],usage=dict(prompt_tokens=8,completion_tokens=3))
        self.w.model.endpoint.request=send
        rows=[dict(role=r,content=c) for r,c in zip(('system','user','assistant','user'),('private','old','history','hello'))]
        self.w.host.bridge.infer('m-now',rows)
        self.assertEqual([r['content'] for r in calls[0]['messages']][1:],['hello'])
        for val in ('dm-private','private','小陈','财务','history','old','dummy-internal-key'):
            self.assertNotIn(val,json.dumps(calls,ensure_ascii=False))
        self.assertNotIn('dummy-internal-key',self.w.control.read_text())
        self.assertEqual(self.cmd('state')['tokens'],dict(input=8,output=3,missing=0))
        self.close();self.env['DE_MODEL_REMOTE_URL']='https://other.test/v1'
        with self.assertRaisesRegex(ValueError,'EXTERNAL_AUTH_REQUIRED'):self.open()

    def test_model_selection(self):
        with self.assertRaisesRegex(ValueError,'MODEL_DENIED'):
            self.cmd('activate',**dict(self.boot,modelName='qwen3:4b'))
        self.assertEqual(self.cmd('state')['status'],'idle')
        self.close();self.env['DE_LOCAL_MODELS']='qwen2.5:1.5b,qwen3:4b';self.open()
        self.cmd('activate',**dict(self.boot,modelName='qwen3:4b'))
        self.close();self.open()
        self.assertEqual(self.cmd('state')['modelName'],'qwen3:4b')
        self.assertEqual(self.w.model.name,'qwen3:4b')
        self.close();self.env.pop('DE_LOCAL_MODELS')
        with self.assertRaisesRegex(ValueError,'MODEL_DENIED'):self.open()

    def test_http(self):
        s=server(self.w,('127.0.0.1',0)); start(s)
        self.addCleanup(s.server_close); self.addCleanup(s.shutdown)
        def call(path,key='',body={}):
            with closing(HTTPConnection('127.0.0.1',s.server_port,timeout=5)) as c:
                c.request('GET' if path=='health' else 'POST','/'+path,json.dumps(body),{'Authorization':'Bearer '+key})
                r=c.getresponse(); return r.status,json.loads(r.read())
        self.assertEqual(call('health')[0],200)
        for op in ('state','activate','pause','resume','route','retire'):
            self.assertEqual(call(op)[0],401)
        self.assertEqual(call('activate',KEY,self.boot)[1]['status'],'running')
        result=call('state',KEY); self.assertEqual(result[0],200)
        self.assertNotIn('runtime-secret',str(result)); self.assertNotIn('dm-private',str(result))

    def test_excel_report(self):
        from sheet16 import report
        from openpyxl import Workbook,load_workbook
        from io import BytesIO
        book=Workbook();sheet=book.active
        for row in [('区域','金额'),('北',10.01),('南',5),('北',2.09)]:sheet.append(row)
        def make():
            raw=BytesIO();book.save(raw);return report(raw.getvalue(),'请按区域汇总金额，降序排名并回传Excel')
        output=make();result=load_workbook(BytesIO(output))
        self.assertEqual(list(result.active.values),[('区域','金额','排名'),('北',12.1,1),('南',5,2)])
        sheet['B2']='=1+2'
        with self.assertRaisesRegex(ValueError,'SHEET_VALUE'):make()
        sheet['B2']=2;sheet['A2']='=SUM(A1)'
        with self.assertRaisesRegex(ValueError,'SHEET_VALUE'):make()

    def test_document_versions(self):
        self.cmd('activate',**self.boot)
        def send(mid,text):
            h=self.w.host
            return h.respond(dict(origin=mid,messages=[{},dict(role='user',content=text)]))['text']
        delivered=[]
        self.w.direct.deliver_document=lambda *args:delivered.append(args)
        self.assertIn('第1版',send('m-a','请新建「工作.md」，内容：# 今日\n跟进 A'))
        self.close();self.open()
        self.w.direct.deliver_document=lambda *args:delivered.append(args)
        self.assertIn('第2版',send('m-b','请在「工作.md」末尾追加：检查 B'))
        self.assertEqual(self.w.direct.saved('工作.md')[1].decode(),'# 今日\n跟进 A\n检查 B')
        self.assertEqual(self.w.host.workspace.read('m-a.md').decode(),'# 今日\n跟进 A')
        self.assertEqual(len(delivered),2)
        for mid,text in [('m-c','新建「工作.md」，内容：覆盖'),('m-d','新建「../x.txt」，内容：越界'),('m-e','在「未知.md」末尾追加：X')]:
            with self.assertRaises(ValueError):send(mid,text)
        self.assertEqual(len(delivered),2)
        self.assertEqual(self.cmd('state')['used'],0)

    def test_token_receipts(self):
        self.cmd('activate',**{**self.boot,'profile':dict(name='小陈',role='财务',limit=10,memory='dm-private')})
        prompt=[dict(role='system',content='hello'),dict(role='user',content='hello')]
        for i,(a,b) in enumerate([(11,2),(3,0),(True,9),(-1,2),(4,None),(1,2**64)]):
            self.f.counts=dict(prompt_eval_count=a,eval_count=b)
            self.w.host.bridge.infer('m-receipt'+str(i),prompt)
        self.close();self.open()
        state=self.cmd('state')
        self.assertEqual(state['used'],6)
        self.assertEqual(state['tokens'],dict(input=14,output=2,missing=4))

    def test_cost_fence(self):
        self.cmd('activate',**dict(self.boot,unitFen=7,budgetFen=10))
        bridge=self.w.host.bridge
        prompt=[dict(role='system',content='hello'),dict(role='user',content='hello')]
        bridge.infer('m-first',prompt)
        with self.assertRaisesRegex(ValueError,'COST_LIMIT'):bridge.infer('m-first',prompt,step=1)
        self.close();self.open()
        with self.assertRaisesRegex(ValueError,'COST_LIMIT'):self.w.host.bridge.infer('m-next',prompt)
        self.assertEqual(len(self.f.calls),1)
        state=self.cmd('state');self.assertEqual((state['used'],state['reservedFen'],state['budgetFen']),(1,7,10))

    def test_group_over_budget(self):
        self.cmd('activate',**dict(self.boot,unitFen=7,budgetFen=3))
        self.f.events.append(dict(id='m-group',sequence=1,author='A-owner',agents=['A-e'],body='小陈，核对订单'))
        self.w.tick()
        self.assertIn('COST_LIMIT',self.f.posts[0]['text'])
        self.assertEqual(self.cmd('state')['status'],'running')
        self.assertEqual(self.cmd('state')['reservedFen'],0)
        self.assertFalse(self.f.calls)

    def test_bad_cost(self):
        for unit,budget in [(True,1),(1,-1),(0,100),(10,0),(2.5,10)]:
            with self.assertRaisesRegex(ValueError,'INVALID_COST'):self.cmd('activate',**dict(self.boot,unitFen=unit,budgetFen=budget))
        self.assertEqual(self.cmd('state')['status'],'idle')

    def plan_fixture(self):
        self.cmd('activate',**self.boot)
        h=self.w.host;outputs=[]
        self.w.direct.deliver_document=lambda *args:outputs.append(args)
        def ask(mid,text):return h.respond(dict(origin=mid,messages=[{},dict(role='user',content=text)]))['text']
        ask('m-source','新建「名单.txt」，内容：B42\nB42\nC33\nA12')
        outputs.clear()
        return ask,outputs

    def test_workspace_discovery(self):
        ask,out=self.plan_fixture()
        ask('m-other','新建「附件.md」，内容：旧记录 C33')
        out.clear()
        msg=ask('m-find','请在工作区查找「C33」并去重后升序发给我')
        self.assertIn('名单.txt:3',msg);self.assertIn('附件.md:1',msg)
        self.assertFalse(out);self.assertFalse(self.f.calls)
        self.assertIn('未找到',ask('m-none','搜索工作区「dm-private」'))
        self.assertIn('名单.txt:1',ask('m-lookup','搜索工作区「B42」'))
        self.f.answer=json.dumps(dict(action='去重→升序'))
        msg=ask('m-apply','请在工作区查找「B42」并把整份文件去重后升序发给我')
        self.assertIn('名单.txt',msg);self.assertEqual(len(out),1)
        self.assertEqual(self.w.direct.saved('处理结果.txt')[1],b'A12\nB42\nC33\n')
        self.assertNotIn('B42',str(self.f.calls))
        self.assertEqual([x['tool'] for x in self.w.host.bridge.activity()['tools'][:2]],['去重→升序','search'])

    def test_discovery_integrity(self):
        ask,out=self.plan_fixture()
        self.w.host.workspace.path('m-source.txt').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'FILE_CHANGED'):ask('m-lookup','搜索工作区「changed」')
        self.assertFalse(out);self.assertFalse(self.f.calls)

    def test_pipeline_repair(self):
        ask,out=self.plan_fixture()
        self.f.answers=[json.dumps(dict(action=a)) for a in ('前几行→去重→降序','去重→降序→前几行')]
        reply=ask('m-task','请把名单.txt先去重再降序，取前2行发给我')
        self.assertIn('去重→降序→前几行',reply)
        self.assertEqual(len(out),1)
        self.assertEqual(self.w.direct.saved('处理结果.txt')[1],b'C33\nB42\n')
        self.assertIn('顺序',self.f.calls[1]['messages'][-1]['content'])
        self.assertNotIn('C33',str(self.f.calls))
        self.assertEqual(self.cmd('state')['used'],2)

    def test_pipeline_invalid(self):
        ask,out=self.plan_fixture()
        self.f.answer=json.dumps(dict(action='去重→id'))
        self.assertIn('未生成',ask('m-plan','名单.txt去重后升序发给我'))
        self.assertEqual(len(self.f.calls),2)
        self.assertFalse(out)

    def test_bash_frequency(self):
        self.cmd('activate',**self.boot)
        h=self.w.host;peer=self.w.direct;outputs=[]
        peer.deliver_document=lambda *args:outputs.append(args)
        def ask(mid,text):return h.respond(dict(origin=mid,messages=[{},dict(role='user',content=text)]))['text']
        ask('m-list','新建「清单.txt」，内容：$(echo SHOULD_NOT_RUN)\n甲\n乙\n甲\n$(echo SHOULD_NOT_RUN)\n甲')
        self.f.answer=json.dumps({'action':'frequency'})
        result=ask('m-run','清单.txt按行统计出现频次，取前2名发给我')
        self.assertIn('频次排行.txt',result)
        self.assertEqual(peer.saved('频次排行.txt')[1].decode(),'次数\t内容\n3\t甲\n2\t$(echo SHOULD_NOT_RUN)\n')
        self.assertNotIn('SHOULD_NOT_RUN',str(self.f.calls))
        self.assertEqual(h.bridge.activity()['tools'][0]['tool'],'frequency')
        self.assertIn('1 到 100',ask('m-max','清单.txt按行统计频次取前101名发给我'))
        self.assertEqual(len(outputs),2)

    def test_brief(self):
        self.cmd('activate',**self.boot)
        h=self.w.host;peer=self.w.direct;outputs=[]
        peer.deliver_document=lambda *args:outputs.append(args)
        def ask(mid,text):return h.respond(dict(origin=mid,messages=[{},dict(role='user',content=text)]))['text']
        peer.peer._api=lambda path:dict(mid='m-a',name='订单.csv',data='QSxCCngsMTIK')
        peer.files('incoming','m-a')
        ask('m-b','新建「跟进.md」，内容：核对 WT7291\n周五回访')
        outputs.clear()
        self.assertIn('请指定',ask('m-c','用订单.csv、缺失.md生成交接简报发给我'))
        self.assertFalse(outputs);self.assertFalse(self.f.calls)
        self.f.answer=json.dumps({'action':'brief'})
        self.assertIn('交接简报.md',ask('m-d','用订单.csv、跟进.md生成交接简报发给我'))
        self.assertEqual(len(outputs),1)
        content=peer.saved('交接简报.md')[1].decode()
        for value in ['B合计：12','WT7291','周五回访','订单.csv','跟进.md']:self.assertIn(value,content)
        self.assertNotIn('WT7291',str(self.f.calls))
        self.assertEqual(self.cmd('state')['used'],1)

    def test_saved_file_task(self):
        self.cmd('activate',**self.boot)
        peer=self.w.direct
        packet=dict(mid='m-order',name='订单.csv',data='QSxCCngsMTIK')
        peer.peer._api=lambda path:packet
        peer.files('incoming','m-order')
        self.close();self.open()
        self.f.answer=json.dumps({'action':'totals'})
        self.f.rows.append(dict(id='m-r',sequence=1,author_id='A-owner',kind='text',body='帮我汇总订单.csv'))
        self.w.tick()
        self.assertIn('B合计：12',self.f.rows[-1]['body'])
        self.assertNotIn('report',self.f.calls[-1]['format']['properties']['action']['enum'])
        self.assertNotIn('x,12',str(self.f.calls))
        self.assertEqual(self.cmd('state')['used'],1)
        self.assertEqual(self.w.host.bridge.activity()['tools'][0]['tool'],'totals')
        self.w.host.workspace.path('m-order.csv').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'FILE_CHANGED'):self.w.direct.saved('订单.csv')

    def test_stream_attachment(self):
        self.cmd('activate',**self.boot)
        self.w.host.dsh_workspace=True
        raw=b'a'*(5*1048576)+b'end'
        paths=[]
        def fetch(path):
            paths.append(path)
            meta=dict(mid='m-large',name='大文件.txt')
            if '?' not in path:return dict(meta,size=len(raw),sha256=hashlib.sha256(raw).hexdigest())
            self.assertFalse(self.w.host.workspace.path('m-large.txt').exists())
            offset=int(path.split('=')[1])
            return dict(meta,data=base64.b64encode(raw[offset:offset+1048576]).decode())
        self.f.fetch=fetch
        self.assertEqual(self.w.direct.files('incoming','m-large'),'m-large.txt')
        self.assertEqual(paths,['/runtime/de-incoming/m-large']+['/runtime/de-incoming/m-large?offset='+str(i) for i in range(0,len(raw),1048576)])
        self.assertEqual(self.w.direct.saved('大文件.txt'),('m-large.txt',raw))

    def test_stream_failure_cleanup(self):
        self.cmd('activate',**self.boot)
        peer=self.w.direct
        meta=dict(mid='m-bad',name='bad.txt')
        for chunk in [dict(data=''),dict(data='!!'),dict(data='eHg='),dict(data='eA==',mid='m-other'),dict(data='eA==',name='other.txt'),dict(data='eA==')]:
            peer.peer._api=lambda path:dict(meta,**chunk) if '?' in path else dict(meta,size=1,sha256='0'*64)
            with self.assertRaises(ValueError):peer.files('incoming','m-bad')
            self.assertEqual(self.w.host.workspace.names(),[])
            with peer.db() as db:self.assertEqual(db.execute('SELECT count(*) FROM received16').fetchone()[0],0)
        self.w.host.workspace.write('m-bad.txt',b'original')
        peer.peer._api=lambda path:dict(meta,data='eA==')
        with self.assertRaises(FileExistsError):peer.files('incoming','m-bad')
        self.assertEqual(self.w.host.workspace.read('m-bad.txt'),b'original')

    def test_stored_over_parse_limit(self):
        from attachment20 import MAX_FILE
        self.cmd('activate',**self.boot)
        self.w.host.dsh_workspace=True
        raw=b'a'*MAX_FILE+b'end'
        meta=dict(mid='m-big',name='big.txt')
        def fetch(path):
            if '?' not in path:return dict(meta,size=len(raw),sha256=hashlib.sha256(raw).hexdigest())
            offset=int(path.split('=')[1])
            return dict(meta,data=base64.b64encode(raw[offset:offset+1048576]).decode())
        self.f.fetch=fetch
        self.f.rows.append(dict(id='m-big',sequence=1,author_id='A-owner',kind='text',body='[附件]'))
        self.w.tick()
        self.assertIn('已完整保存',self.f.rows[-1]['body'])
        self.assertIn('解析',self.f.rows[-1]['body'])
        self.assertEqual(self.w.host.workspace.read('m-big.txt'),raw)
        with self.assertRaisesRegex(ValueError,'ATTACHMENT_SIZE'):self.w.direct.saved('big.txt')
        self.assertFalse(self.f.calls)

    def test_incoming_csv(self):
        from worker16 import analyze_file
        data='客户,金额\n甲,102.01\n乙,22.09\n'.encode()
        self.assertIn('金额合计：124.10',analyze_file('订单.csv',data)[0])
        with self.assertRaisesRegex(ValueError,'CSV_SHAPE'):analyze_file('订单.csv',data+b'A,B,C')
        with self.assertRaisesRegex(ValueError,'FILE_TYPE'):analyze_file('run.exe',data)
        self.assertNotIn('合计',analyze_file('订单.csv',data+b'A,unknown')[0])

    def test_scope(self):
        self.cmd('activate',**self.boot)
        with self.assertRaises(ValueError): self.cmd('activate',**dict(self.boot,tenant='other'))
        with self.assertRaises(ValueError): self.cmd('route',employees=[],contact=None)
        self.cmd('route',employees=self.boot['employees'],contact=None)
        self.cmd('pause'); self.close(); self.open()
        self.assertEqual(self.cmd('state')['status'],'paused')
        self.assertEqual(self.cmd('resume')['status'],'running')
        self.assertEqual(self.cmd('retire')['status'],'retired')
        self.close(); self.open(); self.assertEqual(self.cmd('state')['status'],'retired')
        self.assertFalse((self.root/'employee').exists())
        with self.assertRaises(ValueError): self.cmd('activate',**self.boot)
        self.f.boot.update(employee='A-z'); self.boot.update(employee='A-z',contact='A-z',employees=[dict(self.boot['employees'][0],id='A-z')])
        self.assertEqual(self.cmd('activate',**self.boot)['used'],0)

    def test_multiline_group(self):
        self.cmd('activate',**self.boot)
        self.f.answer='- 核账\n- 复核'
        self.f.events.append(dict(id='m-2',sequence=1,author='A-owner',agents=['A-e'],body='小陈，核对订单'))
        self.w.tick();self.assertEqual(self.f.posts[0]['text'],'核账 复核')

    def test_dm_group_budget_restart(self):
        self.cmd('activate',**self.boot)
        f=self.f
        f.rows.append(dict(id='m-1',sequence=1,author_id='A-owner',kind='text',body='你好'))
        self.w.tick(); self.assertEqual(f.rows[-1]['body'],'结果')
        self.assertIn('dm-private',str(f.calls[0]))
        f.events.append(dict(id='m-2',sequence=1,author='A-owner',agents=['A-e'],body='小陈，核对订单'))
        self.w.tick(); self.assertEqual(f.posts[0]['text'],'结果'); self.assertNotIn('dm-private',str(f.calls[1]))
        self.close(); self.open(); self.assertEqual(self.cmd('state')['used'],2)
        f.rows.append(dict(id='m-3',sequence=3,author_id='A-owner',kind='text',body='继续'))
        self.w.tick(); self.assertEqual(len(f.calls),3); self.assertEqual(f.rows[-1]['body'],'结果')
        self.assertEqual(self.cmd('state')['used'],3)

    def test_external_denied(self):
        self.close()
        for extra in (dict(DE_MODEL_PROVIDER='openai'),dict(DE_MODEL_URL='https://example.org')):
            with self.assertRaises(ValueError): Worker(self.root,dict(self.env,**extra))
        self.open()

    def test_no_cross_owner(self):
        self.f.rows.append(dict(id='m-x',sequence=1,author_id='someone-else'))
        with self.assertRaises(ValueError): self.cmd('activate',**self.boot)
        self.assertEqual(self.cmd('state')['status'],'idle')
        self.assertFalse(self.f.calls)

    def test_current_owner_binding(self):
        with self.assertRaisesRegex(ValueError, 'DM_SCOPE'):
            self.cmd('activate',**dict(self.boot,nativeOwner='unrelated'))
        self.assertFalse(self.f.calls)

    def test_native_owner_and_token_renewal(self):
        def native(prefix, member):
            return prefix+hashlib.sha256(json.dumps(['t1',member],separators=(',',':')).encode()).hexdigest()[:32]
        group = native('g-','')
        self.f.boot.update(group=group); self.boot.update(group=group)
        self.cmd('activate',**self.boot)
        self.f.rows.append(dict(id='m-native',sequence=1,author_id=native('u-','A-owner'),kind='text',body='你好'))
        self.w.tick(); self.assertEqual(self.f.rows[-1]['body'],'结果')
        self.cmd('pause')
        renewed = self.cmd('activate',**dict(self.boot,expires=time.time()+4000))
        self.assertEqual((renewed['used'],renewed['status']),(1,'paused'))
        with self.assertRaises(ValueError): self.cmd('activate',**dict(self.boot,owner='other'))

    def test_expired_and_missing_ledger(self):
        with self.assertRaises(ValueError): self.cmd('activate',**dict(self.boot,expires=1))
        self.cmd('activate',**self.boot); self.close()
        (self.root/'employee/requests.sqlite').unlink()
        with self.assertRaisesRegex(ValueError,'LEDGER_MISSING'): self.open()

    @unittest.skipUnless(sys.platform=='linux','Linux file lease')
    def test_exclusive_volume(self):
        with self.assertRaises(BlockingIOError): Worker(self.root,self.env)


if __name__=='__main__': unittest.main()
