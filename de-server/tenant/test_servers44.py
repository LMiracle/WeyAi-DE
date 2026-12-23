import unittest, tempfile, os, json
from pathlib import Path
from unittest.mock import patch
from org16 import Org
from nodes20 import Registry,validate_report
from fleet16 import Fleet
from servers44 import Servers

class ServerTest(unittest.TestCase):
    def test_preparation_is_not_placement(self):
        from nodes20 import now
        nid='e'*32
        with self.org._tx(True) as db:
            db.execute("INSERT INTO nodes20(tenant,id,name,token_hash,expires,seq,seen,report) VALUES(?,?,?,?,?,?,?,?)",('platform',nid,'qa','test',now()+60,3,now(),json.dumps(dict(dockerStatus='running',migrationImage=True,imageMissing=True))))
            db.execute("INSERT INTO server_jobs44(id,node,stage) VALUES('qa',?,'ready')",(nid,))
        self.assertFalse(self.servers.admitted(nid))
        self.assertTrue(self.servers.admitted(nid,prepare=True))
        with self.org._tx(True) as db:db.execute("UPDATE server_jobs44 SET stage='waiting' WHERE node=?",(nid,))
        self.assertFalse(self.servers.admitted(nid,prepare=True))
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.org=Org(self.root/'org.sqlite','qa-platform');self.nodes=Registry(self.org)
        self.fleet=Fleet(self.root/'fleet.sqlite',[])
        self.servers=Servers(self.org,self.nodes,self.fleet,None)
        self.body=dict(name='测试节点',ip='192.168.12.7',port=2222,user='ops',method='password',secret='QA-SENSITIVE',fingerprint='SHA256:'+'a'*43)
        self.enterContext(patch.dict(os.environ,{'DE_SSH_ALLOW':'192.168.12.7:2222'}))
    def test_no_secrets(self):
        with patch('servers44.invoke',return_value=dict(hostname='worker',installed=False,arch='x86_64',docker=False,compose=False,admin=True,freeKiB=12345678)):
            self.servers.request('qa-platform','serverTest',self.body)
        rows=self.servers.overview('qa-platform')['jobs'];self.assertEqual(rows[0]['stage'],'tested')
        self.assertNotIn('QA-SENSITIVE',json.dumps(rows));self.assertNotIn(b'QA-SENSITIVE',(self.root/'org.sqlite').read_bytes())
    def test_policy(self):
        for change in [dict(ip='127.0.0.1'),dict(ip='192.168.12.8'),dict(port=22),dict(user='-x'),dict(fingerprint=''),dict(command='echo')]:
            with self.assertRaises(ValueError):self.servers.request('qa-platform','serverTest',dict(self.body,**change))
        with self.assertRaises(ValueError):self.servers.overview('not-admin')
    def test_global(self):
        self.nodes.admin('qa-platform','nodeInvite',{'name':'existing'})
        row,=self.servers.overview('qa-platform')['nodes'];self.assertEqual(row['status'],'pending');self.assertEqual(row['employees'],[])
        self.assertNotIn('token',row)
