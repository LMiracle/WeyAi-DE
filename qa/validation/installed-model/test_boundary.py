import json, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from boundary import project, public_answer, claim, sample, Gate

class Boundary(unittest.TestCase):
    n='001abc1234567890'
    def event(self):
        return dict(event='model-input',text=sample(self.n),requestSha='a'*64)
    def test_exact_projection(self):
        b=project(self.event(),self.n);self.assertEqual(set(b),{'messages','stream','max_tokens'});self.assertEqual(len(b['messages']),2);self.assertEqual(b['messages'][1],{'role':'user','content':sample(self.n)});self.assertFalse(b['stream']);self.assertNotIn('合计2779元。',str(b))
    def test_fail_closed(self):
        for v in [dict(self.event(),extra='history'),dict(self.event(),text='other'),dict(self.event(),requestSha='no'),dict(self.event(),event='other')]:
            with self.assertRaises(Gate):project(v,self.n)
    def test_public_content_only(self):
        choice={'message':{'role':'assistant','content':'合计2779元。','reasoning_content':'NOT-PUBLIC'},'finish_reason':'stop'}
        def parse(choice):return public_answer('application/json',json.dumps({'choices':[choice]}).encode())
        self.assertEqual(parse(choice),'合计2779元。')
        for c in [dict(choice,finish_reason='length'),dict(choice,message=dict(choice['message'],tool_calls=[{}])),dict(choice,message=dict(choice['message'],content='private explanation'))]:
            with self.assertRaises(Gate):parse(c)
    def test_budget_is_exclusive(self):
        with tempfile.TemporaryDirectory() as t:
            path=Path(t)/'claim.json';claim(path,self.n,'a'*64);before=path.read_bytes()
            with self.assertRaises(FileExistsError):claim(path,self.n,'a'*64)
            self.assertEqual(before,path.read_bytes())
if __name__=='__main__':unittest.main()
