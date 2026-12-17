import sys,tempfile,time,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_turn_host import Peer,TurnHost,DEFAULT,revision_digest,ROOT

class Machine(unittest.TestCase):
    def test_repair_and_restart(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'dist') as d:
            root=Path(d)/'employee';root.mkdir()
            record=dict(profile=DEFAULT,digest=revision_digest(DEFAULT))
            job=dict(origin='m-script',messages=[dict(role='system',content='fixed'),dict(role='user',content='请用 Python 处理数据并生成报告')])
            with TurnHost(Peer(),root,record) as h:
                h.resume(time.time()+50)
                h.workspace.write('input.txt',b'83')
                calls=[]
                def infer(mid,rows):
                    calls.append(rows)
                    if len(calls)==1:return '```bash\necho repair-needed >&2; exit 7\n```'
                    self.assertIn('repair-needed',str(rows))
                    return """```bash
set -e
test ! -e /mnt/d && test ! -e /work/../requests.sqlite && test ! -e /init
[ $(id -u) -ne 0 ]
python3 - <<'PY'
from pathlib import Path
Path('报告.txt').write_text(str(int(Path('input.txt').read_text())*2))
PY
cat 报告.txt
```"""
                h.bridge._infer=infer
                self.assertIn('166',h.respond(job)['text'])
                self.assertEqual(h.bridge.used(),2)
            with TurnHost(Peer(),root,record) as h:
                h.resume(time.time()+30)
                self.assertEqual(h.workspace.read('报告.txt'),b'166')
                with self.assertRaisesRegex(ValueError,'DUPLICATE_ORIGIN'):h.respond(job)
            h.remove_workspace()
            self.assertFalse(root.exists())

if __name__=='__main__':unittest.main()
