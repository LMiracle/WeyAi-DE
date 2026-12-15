"""Release page HTTP contract; never sends artifacts, starts a VM or contacts IM."""
import http.client
import json
import sqlite3
from contextlib import closing
import secrets
import tempfile
import threading
import unittest
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT/'de-server/release'), str(HERE.parent/'server-release')]
from test_gate import A, B, D, M, BODY
from ledger import Ledger, Refused, key
from admin_web import admin_api, config_rows
from control import Control

PAGE = '/admin/employees/A-sales/release'

class Page(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=HERE); self.addCleanup(temp.cleanup)
        self.ledger = Ledger(Path(temp.name)/'test.sqlite'); self.ledger.enroll(BODY['target'], BODY['binding'])
        self.digest = self.ledger.stage(BODY); self.who = {r:secrets.token_hex(24) for r in (A,B,D,M)}

        class Seat:
            def identity(self): return BODY['binding']
        self.source = BODY
        self.srv = admin_api(Control(self.ledger, lambda:self.source, Seat()), {v:k for k,v in self.who.items()}.get)
        t = threading.Thread(target=self.srv.serve_forever); t.start()
        self.addCleanup(t.join); self.addCleanup(self.srv.server_close); self.addCleanup(self.srv.shutdown)
        self.origin = f'http://127.0.0.1:{self.srv.server_port}'
    def req(self, role, op='', method='GET', data=None, origin=None):
        c = http.client.HTTPConnection('127.0.0.1', self.srv.server_port, timeout=5)
        h = {} if role is None else {'Authorization':'Bearer '+self.who[role]}
        if method=='POST': h.update({'Content-Type':'application/x-www-form-urlencoded','Origin':origin or self.origin})
        try:
            c.request(method,PAGE+op, data, h); r=c.getresponse(); return r.status, r.read().decode(), dict(r.getheaders())
        finally: c.close()
    def test_review_and_permissions(self):
        s,t,h=self.req(A); self.assertEqual(s,200); self.assertIn('批准此发布',t); self.assertIn(self.digest,t)
        self.assertEqual(h['Cache-Control'],'no-store'); self.assertNotIn(self.who[A],t)
        self.assertNotIn('批准此发布',self.req(M)[1]); self.assertEqual(self.req(None)[0],401)
        s,t,_=self.req(B); self.assertEqual(s,404); self.assertNotIn(BODY['target']['host'],t)
    def test_writes_and_prg(self):
        b='digest='+self.digest
        self.assertEqual(self.req(A,'/approve','POST',b,'http://invalid.example')[0],403)
        self.assertEqual(self.req(A,'/approve','POST',b,'null')[0],403)
        self.assertEqual(self.req(M,'/approve','POST',b)[0],403)
        self.assertEqual(self.req(B,'/approve','POST',b)[0],404)
        self.assertEqual(self.req(A,'/approve','POST',b+'&'+b)[0],400)
        self.assertEqual(self.req(D,'/deploy','POST',b)[0],409)
        self.assertIsNone(self.ledger.view(A,'A-sales')['approved_by'])
        s,_,h=self.req(A,'/approve','POST',b); self.assertEqual(s,303); self.assertEqual(h['Location'],PAGE)
        self.assertEqual(self.ledger.view(M,'A-sales')['approved_by'],A.actor)
        self.assertIn('部署到登记主机',self.req(D)[1]); self.assertNotIn('部署到登记主机',self.req(A)[1])
    def test_stale_page(self):
        self.source=dict(BODY,cli_version='test-revision'); self.ledger.stage(self.source)
        s,t,_=self.req(A,'/approve','POST','digest='+self.digest)
        self.assertEqual(s,409); self.assertIn('重新核对',t); self.assertIsNone(self.ledger.view(A,'A-sales')['approved_by'])

class ConfigDiff(unittest.TestCase):
    def test_same_scope_and_tamper_refusal(self):
        with tempfile.TemporaryDirectory(dir=HERE) as td:
            path=Path(td)/'cfg.sqlite';scope=('A','A-sales');old={'owner':'first'};cur={'owner':'next'}
            pin=key([1,*scope,2,cur]); body=dict(BODY,config_approval=pin)
            with closing(sqlite3.connect(path)) as db:
                for table in ('approved','revisions'):
                    db.execute(f'create table {table}(tenant,employee,revision,snapshot,digest)')
                    db.execute(f'insert into {table} values(?,?,?,?,?)',(*scope,2,json.dumps(cur),pin))
                db.execute('insert into revisions values(?,?,?,?,?)',(*scope,1,json.dumps(old),key([1,*scope,1,old])))
                db.execute('insert into revisions values(?,?,?,?,?)',('B',scope[1],8,'{}','unrelated'));db.commit()
                self.assertEqual(config_rows(path,body),[('负责人','first → next')])
                db.execute("update revisions set snapshot='{}' where tenant='A' and revision=1");db.commit()
                with self.assertRaisesRegex(Refused,'CONFIG_APPROVAL'):config_rows(path,body)

if __name__=='__main__':unittest.main()
