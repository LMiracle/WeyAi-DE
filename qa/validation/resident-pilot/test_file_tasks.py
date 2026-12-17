import io, json, os, secrets, sys, tempfile, threading, time, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[3]/'de-client/resident'))
import agent_loop, file_tasks
from employee_runtime import Runtime
from model_bridge import ModelBridge
from resident_capability import Workspace


class FileTasks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.w = Workspace(self.folder/'files')
        self.h = SimpleNamespace(workspace=self.w, lock=threading.Lock(), _check=Mock(),
                                 profile={'model':'online'}, bridge=Mock())
        self.name = 'in_0123456789abcd_机密册.xlsx'
        self.w.write(self.name, b'invalid')

    def ask(self, text, action, inputs=None, mid='m-one'):
        if isinstance(self.h.bridge, Mock):
            self.h.bridge.infer.return_value = json.dumps(action, ensure_ascii=False)
        rows = [dict(role='system',content='private profile'),dict(role='user',content='old user'),
                dict(role='assistant',content='private totals'),dict(role='user',content=text)]
        return file_tasks.run(self.h, 1, mid, rows, inputs or [self.name])

    def test_projection_and_dialogue(self):
        self.assertEqual(self.ask('机密册.xlsx 先放一边，你好', {'tool':'final','arg':'你好'}), ('你好',None,None))
        prompt = self.h.bridge.infer.call_args.args[1]
        self.assertEqual(prompt[0], dict(role='system',content=agent_loop.POLICY))
        self.assertEqual(len(prompt),2)
        self.assertLessEqual(len(prompt[1]['content'].encode()),800)
        for token in ('机密册','private','old user','invalid','0123456789abcd'):
            self.assertNotIn(token,str(prompt))

    def test_online_envelope(self):
        action = {'tool':'sum','file':2,'group':'客户','value':'应收'}
        raw = json.dumps({'tool':'final','arg':json.dumps(action)})
        self.assertEqual(file_tasks._action(raw),action)
        self.assertIsNone(self.ask('长'*801,action)[2])
        self.h.bridge.infer.assert_not_called()

    def test_no_code(self):
        self.w.runtime = Mock()
        self.assertIsNone(self.ask('任意', {'tool':'python','arg':'open("x","w")'})[2])
        self.w.runtime.run.assert_not_called()

    def test_revoked(self):
        self.h._check.side_effect = [None,ValueError('REVOKED')]
        with self.assertRaisesRegex(ValueError,'REVOKED'):
            self.ask('继续', {'tool':'rank'})

    @unittest.skipUnless(os.getenv('WEY_FILE_RUNTIME')=='1','requires WSL runtime kit')
    def test_runtime(self):
        import openpyxl
        rt = Runtime(secrets.token_hex(8))
        self.assertFalse(rt.exists())
        self.addCleanup(rt.remove_if_present)
        rt.ensure()
        self.w.runtime = rt
        book = openpyxl.Workbook()
        ws = book.create_sheet('明细甲')
        ws.append(['标题'])
        ws.append(['净重','备注','工区'])
        for row in [(2.25,'private','东'),(8,None,'西'),('3.25',None,'东'),(8,None,'北')]:
            ws.append(row)
        buf = io.BytesIO(); book.save(buf)
        self.w.write('data.xlsx',buf.getvalue())
        inputs = [self.name,'data.xlsx']
        plan = dict(tool='sum',file=2,sheet='明细甲',header=2,group='工区',value='净重')
        answer,_,out = self.ask('按工区汇总净重',plan,inputs)
        self.assertTrue(out,answer)
        self.assertIn('21.5',answer)
        self.assertNotIn('private',answer)
        answer,_,rank = self.ask('再加排名页',dict(tool='rank'),inputs+[out])
        self.assertTrue(rank,answer)
        self.assertNotEqual(out,rank)
        result = openpyxl.load_workbook(io.BytesIO(self.w.read(rank)))
        self.assertEqual(result.sheetnames[-2:],['汇总','排名'])
        self.assertEqual(list(result['排名'].values)[1:],[(1,'西',8),(1,'北',8),(3,'东',5.5)])
        self.assertEqual(self.w.read('data.xlsx'),buf.getvalue())
        self.assertIsNone(self.ask('重算',dict(plan,value='不存在'),inputs)[2])
        self.assertIsNone(self.ask('坏文件',dict(tool='sum'))[2])
        if os.getenv('WEY_FILE_QWEN')=='1':
            bridge = ModelBridge(self.folder,'a'*64,'local',4)
            self.addCleanup(bridge.close)
            bridge.activate(time.time()+150)
            self.h.bridge = bridge; self.h.profile['model']='local'
            answer,_,out = self.ask('请按工区汇总净重，生成Excel文件。',None,['data.xlsx'])
            self.assertTrue(out,answer)
            answer,_,rank = self.ask('在刚才的结果里再加一张排名表。',None,[out],'m-two')
            self.assertTrue(rank,answer)
            self.assertIn('排名',openpyxl.load_workbook(io.BytesIO(self.w.read(rank))).sheetnames)


if __name__ == '__main__': unittest.main()
