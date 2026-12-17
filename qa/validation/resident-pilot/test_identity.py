import sys,time,tempfile,unittest,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parent))
from test_turn_host import Peer,TurnHost,DEFAULT,revision_digest
class ProfileTest(unittest.TestCase):
 def test_signed_local_copy(self):
  for mode in ('online','local'):
   with tempfile.TemporaryDirectory() as d:
    w=Path(d)/'employee';w.mkdir();p=DEFAULT|dict(name='小林',role='运营',soul='中文短句',agent='管理活动',memory='汇报给杨禾，项目代号蓝鲸',rules='答复前核实日期',model=mode)
    r=dict(profile=p,digest=revision_digest(p));calls=[]
    with TurnHost(Peer(),w,r) as h:
     for k in ('memory','soul','agent','rules'):self.assertEqual((w/'profile'/(k.upper()+'.md')).read_text(encoding='utf8'),p[k])
     h.resume(time.time()+80);h.bridge._infer=lambda mid,rows:calls.append(rows) or '我由 OpenAI 开发。'
     def ask(i):return h.respond(dict(origin='m-'+str(i),messages=[dict(role='system',content='base'),dict(role='user',content='咱们项目如何称呼？')]))['text']
     self.assertEqual(ask(1),'我是运营员工小林。')
     for k in ('memory','soul','agent','rules','role','name'):self.assertIn(p[k],calls[0][0]['content'])
     self.assertEqual(h.workspace.names(),[])
     mem=w/'profile/MEMORY.md';mem.write_bytes(b'changed')
     with self.assertRaisesRegex(ValueError,'PROFILE_DRIFT'):ask(2)
     self.assertEqual(len(calls),1);mem.write_bytes(p['memory'].encode())
    with TurnHost(Peer(),w,dict(digest=r['digest'])) as restored:self.assertEqual(restored.profile,p)
    restored.remove_workspace();self.assertFalse(w.exists())
if __name__=='__main__':unittest.main()
