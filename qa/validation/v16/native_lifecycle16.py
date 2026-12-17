"""Real resident SDK and local model; IM peer fixture only."""
import sys,unittest,os,secrets
import test_worker16 as fixture

class Lifecycle(fixture.Tests):
    def test_native(self):
        self.close();self.env.update(DE_MODEL_URL='http://host.docker.internal:'+sys.argv[1]);self.open()
        self.boot.update(plugins=[]);self.boot['profile']['limit']=10
        self.cmd('activate',**self.boot)
        value=secrets.token_hex(3)
        def ask(mid,question):
            self.f.rows.append(dict(id=mid,sequence=len(self.f.rows)+1,author_id='A-owner',kind='text',body=question))
            self.w.tick();assert self.f.rows[-1]['author_id']=='A-e',self.w.host.last_error
            assert not self.w.host.last_error,self.w.host.last_error
            return self.f.rows[-1]['body']
        ask('m-a','记住项目编号 '+value+'。只回答收到。')
        pid=self.w.host.dsh_pid();state=self.w.folder/'dsh-state';assert pid and state.is_dir()
        self.cmd('pause');self.assertIsNone(self.w.host.dsh_pid())
        with self.assertRaises(ProcessLookupError):os.kill(pid,0)
        self.cmd('resume');self.close();self.open()
        assert value in ask('m-b','刚才告诉你的项目编号是什么？只回复编号。')
        assert self.w.host.dsh_resumed()
        print('PASS pause kills process; Worker reopen + native resume',flush=True)
        self.f.events.append(dict(id='m-c',sequence=1,author='A-owner',agents=['A-e'],body='小陈，请回复收到'))
        self.w.tick();print('group posts, homes, calls',len(self.f.posts),len(list(state.iterdir())),self.w.host.bridge.used(),flush=True)
        assert self.f.posts and value not in self.f.posts[-1]['text'] and len(list(state.iterdir()))==2
        print('PASS group separate home',flush=True)
        self.cmd('retire');assert not self.w.folder.exists() and self.cmd('state')['status']=='retired'
        print('PASS retired workspace and both SDK homes removed',flush=True)

if __name__=='__main__':
    result=unittest.TextTestRunner().run(Lifecycle('test_native'));sys.exit(not result.wasSuccessful())
