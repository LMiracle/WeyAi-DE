"""Offline owner-learning tests. No worker, account or real model required."""
import shutil, sqlite3, sys, tempfile, threading, time, unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[3]
RUNTIME=ROOT/'de-client/runtime16'
sys.path[:0]=[str(RUNTIME),str(ROOT/'de-client/resident')]
from memory16 import OwnerMemory
from model_bridge import ModelBridge

class Deferred(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.folder=Path(tmp.name).resolve()
        self.bridge=ModelBridge(self.folder,'a'*64,'local');self.addCleanup(self.bridge.close)
        self.bridge.bind_cost(1,10,False);self.bridge.activate(time.time()+120)
        self.host=NS(folder=self.folder,bridge=self.bridge)
        self.boot=dict(tenant='org',employee='emp',owner='owner',direct='dm')
        self.model=NS(target=['local','http://127.0.0.1:1'],name='test')
    def memory(self,employee='emp'):
        m=OwnerMemory(self.host,dict(self.boot,employee=employee),self.model,lambda:self.fail('foreground claim'))
        self.addCleanup(m.close)
        return m
    def test_busy_capture_cannot_hold_next_turn_or_borrow_claims(self):
        m=self.memory();started=threading.Event();release=threading.Event();done=threading.Event()
        ids=[]
        def capture(data,reserve):
            started.set();release.wait(3)
            for _ in range(2):
                key=reserve();ids.append(key);self.bridge.receipt(key,3,1)
            done.set();return dict(keywordOnly=False,notice='')
        m._run=capture;m.start();self.addCleanup(release.set)
        m.defer('s','m-one','q','a');self.assertTrue(started.wait(2))
        before=time.monotonic()
        self.assertEqual(m.invoke('s','m-two','q2'),'')
        key=self.bridge.reserve_dsh('m-two',0,self.bridge.generation);self.bridge.receipt(key,5,2)
        m.defer('s','m-one','q','a')
        self.assertLess(time.monotonic()-before,1)
        release.set();self.assertTrue(done.wait(2));m.close()
        self.assertEqual(len(set(ids)),2);self.assertNotIn(key,ids)
        self.assertEqual(self.bridge.usage16(),(3,dict(input=11,output=4,missing=0)))
        self.assertEqual(self.bridge.activity()['messages'],1)
    def test_restart_isolation_and_post_commit_recovery(self):
        m=self.memory();m.defer('s','m-a','same','a');m.defer('s','m-b','same','a')
        other=self.memory('someone');self.assertNotEqual(other.queue,m.queue)
        other.start();other.close()
        with closing(sqlite3.connect(m.queue)) as db:
            stamp=db.execute('select stamp from jobs where mid=?',('m-a',)).fetchone()[0]
        m.db.parent.mkdir(parents=True,exist_ok=True)
        with closing(sqlite3.connect(m.db)) as db,db:
            db.execute('create table traces(session_id,ts,user_text,vec_summary)')
            db.execute('insert into traces values(?,?,?,?)',('s',stamp,'same',b'v'))
        recovered=self.memory();seen=[];finished=threading.Event()
        def capture(data,reserve):
            seen.append(data['mid']);finished.set();return dict(keywordOnly=False,notice='')
        recovered._run=capture;recovered.start();self.assertTrue(finished.wait(2));recovered.close()
        self.assertEqual(seen,['m-b'])
        recovered.defer('s','m-b','same','a')
        with closing(sqlite3.connect(m.queue)) as db:
            self.assertEqual(db.execute('select mid,question,answer from jobs order by mid').fetchall(),[('m-a',None,None),('m-b',None,None)])
    def test_attached_reply_delivery_and_next_turn_while_learning(self):
        import employee_dsh as dsh
        from contextlib import contextmanager
        started=threading.Event();release=threading.Event();sent=[]
        work=self.folder/'work';work.mkdir()
        self.host.workspace=NS(root=work,names=lambda:[p.name for p in work.iterdir()],
            check=lambda p:p,path=lambda name:work/name,read=lambda name:(work/name).read_bytes())
        self.host.peer=NS(_deliver=lambda *a:sent.append(a))
        self.host.resume=self.bridge.activate;self.host.profile={};self.model.external=False
        @contextmanager
        def provider(endpoint,name,reserve,*args,**kw):
            nonlocal claim
            claim=reserve
            yield NS(url='http://127.0.0.1:1234/v1',fault=None)
        def claim():raise AssertionError("missing provider")
        class Runtime:
            events=[];p=NS(poll=lambda:None,wait=lambda timeout:None)
            def __init__(self,home,*args):home.mkdir(parents=True)
            def resume_existing(self,*args):return False
            def close(self):pass
            def rpc(self,*args):pass
            def prompt(self,sid,text):
                claim();(work/'note.md').write_text('body');return 'note.md'
        def run(self,data,reserve):
            if 'answer' in data:started.set();release.wait(5)
            return dict(keywordOnly=False,notice='')
        with patch.object(dsh,'Runtime',Runtime),patch.object(dsh,'system',return_value='persona'),patch.object(dsh,'local_provider',provider),patch.object(OwnerMemory,'_run',run):
            dsh.attach(self.host,self.model,dict(self.boot,plugins=[]));self.host.resume(time.time()+60)
            try:
                before=time.monotonic()
                for mid in ('m-first','m-next'):
                    self.assertEqual(self.host.dsh_reply(dict(origin=mid,messages=[dict(content='question')])),'note.md')
                    self.assertTrue(started.wait(2))
                self.assertLess(time.monotonic()-before,3)
                self.assertEqual(sent,[('m-first','note.md','text/markdown',b'body')])
                self.assertEqual(self.bridge.used(),2)
            finally:release.set();self.host.dsh_close()
    def test_pause_kills_child_and_resume_recovers(self):
        m=self.memory()
        m.command=[sys.executable,'-c',"import pathlib,time;pathlib.Path('started').touch();time.sleep(30)"]
        m.start();m.defer('s','m-a','q','a')
        flag=m.folder/'started';end=time.monotonic()+3
        while not flag.exists() and time.monotonic()<end:time.sleep(.01)
        self.assertTrue(flag.exists());self.bridge.pause();before=time.monotonic();m.close()
        self.assertLess(time.monotonic()-before,2)
        event=threading.Event()
        def capture(data,reserve):event.set();return dict(keywordOnly=False,notice='')
        m._run=capture;self.bridge.activate(time.time()+60);m.start();self.assertTrue(event.wait(2))
    @unittest.skipUnless((ROOT/'dist/dsh16/memory/index.mjs').exists() and shutil.which('node'),'requires staged MemOS and Node')
    def test_real_capture_without_pre_step(self):
        m=self.memory();adapter=self.folder/'adapter.mjs'
        source=(RUNTIME/'memos16.mjs').read_text(encoding='utf8').replace('/opt/weyai-memory/index.mjs',(ROOT/'dist/dsh16/memory/index.mjs').as_uri())
        source=source.replace('const session={',"listeners.delete('agent/pre-step');const session={")
        adapter.write_text(source,encoding='utf8');m.command=[shutil.which('node'),str(adapter)]
        m.defer('s','m-a','remember blue cover','OK');m.start()
        end=time.monotonic()+15
        while time.monotonic()<end:
            with closing(sqlite3.connect(m.queue)) as db:
                if db.execute('select question from jobs').fetchone()==(None,):break
            time.sleep(.05)
        m.close()
        with closing(sqlite3.connect(m.queue)) as db:
            self.assertEqual(db.execute('select question from jobs').fetchone(),(None,))
        with closing(sqlite3.connect(m.db)) as db:
            self.assertEqual(db.execute('select user_text,agent_text from traces').fetchall(),[('remember blue cover','OK')])

if __name__=='__main__':unittest.main()
