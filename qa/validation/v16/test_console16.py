import json,secrets,sys,tempfile,threading,unittest,urllib.request,urllib.error
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[3]/'de-server/tenant'))
from console16 import serve

class Console(unittest.TestCase):
    def test_console(self):
        with tempfile.TemporaryDirectory() as d:
            root=secrets.token_hex(32)
            server=serve(('127.0.0.1',0),Path(d),root,lambda payload: (_ for _ in ()).throw(OSError()))
            threading.Thread(target=server.serve_forever,daemon=True).start()
            try:
                base='http://127.0.0.1:'+str(server.server_port)
                def call(token,op,**body):
                    req=urllib.request.Request(base+'/api/'+op,json.dumps(body).encode(),{'Content-Type':'application/json','Authorization':'Bearer '+token})
                    try:
                        with urllib.request.urlopen(req,timeout=4) as res:return json.load(res)
                    except urllib.error.HTTPError as e:return e.code
                a,b=[call(root,'createTenant',name=n,adminName='主管') for n in '甲乙']
                self.assertEqual(a['sync'],'pending')
                dep=call(a['token'],'createDepartment',name='销售')
                m=call(a['token'],'createMember',name='陈',department=dep['id'])
                self.assertEqual(call(b['token'],'setMember',id=m['id'],active=False),404)
                self.assertEqual(call(m['token'],'createDepartment',name='测试'),403)
                self.assertEqual(call(m['token'],'state')['members'][0]['name'],'陈')
                self.assertEqual(call(a['token'],'state')['sync'],'pending')
                call(root,'setTenant',id=a['id'],active=False)
                self.assertEqual(call(m['token'],'state'),403)
                self.assertEqual(call(b['token'],'state')['members'],[])
            finally:server.shutdown();server.server_close()
if __name__=='__main__':unittest.main()
