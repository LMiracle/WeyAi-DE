"""Offline mutations of a completed local run. Never run a worker or issue messages."""
import json,sys,unittest,tempfile
from pathlib import Path
import runpy
audit=runpy.run_path(str(Path(__file__).with_name('stability_receipt7.py')))['audit']

class Receipt(unittest.TestCase):
    def setUp(self):
        self.rows=[json.loads(x) for x in recorded.read_bytes().splitlines()]
        self.assertEqual(audit(recorded,600)['summary']['interrupted'],1)
    def reject(self):
        with tempfile.TemporaryDirectory(dir=recorded.parent) as folder:
            path=Path(folder)/'changed.jsonl'
            path.write_bytes(b''.join(json.dumps(x).encode()+b'\n' for x in self.rows))
            with self.assertRaises(AssertionError):audit(path,600)
    def test_wrong_backlog(self):
        self.rows[-1]['backlogMs'][0]+=1;self.reject()
    def test_duplicate_terminal(self):
        self.rows.append(self.rows[-1]);self.reject()
    def test_wrong_restart(self):
        for x in self.rows:
            if x['event'] in ('model-entered','restarted'):x['container']='000000000000'
        self.reject()
    def test_time_claim(self):
        self.rows[-1]['steadySeconds']+=600;self.reject()
    def test_unknown_phase(self):
        for x in self.rows:
            if x.get('phase')=='peer0':x['employee']=next(y['employee'] for y in self.rows if y.get('phase')=='interrupt0')
        self.reject()
    def test_no_finish(self):
        self.rows.pop();self.reject()

if __name__=='__main__':
    recorded=Path(sys.argv.pop(1));unittest.main()
