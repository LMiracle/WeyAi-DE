"""Loopback KB contract with disposable TLS and slot wrap; no external peers."""
import hashlib
import json
import os
import ssl
import subprocess
import tempfile
import threading
import unittest
from http.client import HTTPConnection, HTTPSConnection
from pathlib import Path
from unittest.mock import patch

from console16 import serve
from fleet16 import Fleet
from org16 import Org
from provider16 import Provider, MODEL

TOKEN = 'k' * 32
ROOT = 'r' * 32
URL = 'https://model.invalid/v1'
PATH = '/internal/kb/digital-employees'
ACTOR = dict(org_id='100', user_id='11')


class Directory(unittest.TestCase):
    def setUp(self):
        self.data = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, {'DE_WEYTOKEN_URL': URL, 'DE_IM_URL': 'unused',
            'DE_SLOTS': 'one,two', 'DE_KB_DIRECTORY_TOKEN': TOKEN}))
        self.org = Org(self.data/'org.sqlite', ROOT)
        self.fleet = Fleet(self.data/'fleet.sqlite', ['one', 'two'])
        self.provider = Provider(self.fleet)
        self.t = self.org.dispatch(ROOT, 'createTenant', dict(name='A'))['id']
        self.owner = self.member('11')
        self.other = self.member('12')

    def member(self, user):
        dept = self.org.dispatch(ROOT, 'createDepartment', dict(tenantId=self.t, name=user))['id']
        person = self.org.dispatch(ROOT, 'createMember', dict(tenantId=self.t, department=dept, name=user))['id']
        self.org.dispatch(ROOT, 'bindWey', dict(tenantId=self.t, id=person, orgId='100', userId=user))
        return person

    def start(self, tls=True):
        server = serve(('127.0.0.1', 0), self.data, ROOT)
        self.addCleanup(server.server_close)
        self.client = HTTPConnection
        if tls:
            cert, key = self.data/'cert.pem', self.data/'key.pem'
            subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1',
                            '-subj','/CN=localhost','-addext','subjectAltName=IP:127.0.0.1',
                            '-keyout',key,'-out',cert], check=True, stderr=subprocess.DEVNULL)
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(cert, key)
            server.socket = ctx.wrap_socket(server.socket, server_side=True)
            trust = ssl.create_default_context(cafile=str(cert))
            self.client = lambda *a, **kw: HTTPSConnection(*a, context=trust, **kw)
        thread = threading.Thread(target=server.serve_forever, args=(0.02,))
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        self.port = server.server_port

    def post(self, body, status, token=TOKEN, path=PATH):
        conn = self.client('127.0.0.1', self.port, timeout=10)
        try:
            conn.request('POST', path, body if isinstance(body, str) else json.dumps(body),
                         {'Content-Type':'application/json', 'Authorization':'Bearer '+token})
            resp = conn.getresponse()
            result = json.load(resp)
            self.assertEqual(resp.status, status, result)
            if status != 200:
                self.assertEqual(result, {'error':{403:'FORBIDDEN',400:'INVALID_REQUEST',404:'NOT_FOUND'}[status]})
            return result
        finally:
            conn.close()

    def test_default_off(self):
        del os.environ['DE_KB_DIRECTORY_TOKEN']
        self.start(False)
        self.post(ACTOR, 404)

    def test_weak_off(self):
        os.environ['DE_KB_DIRECTORY_TOKEN'] = TOKEN[:-1]
        self.start(False)
        self.post(ACTOR, 404, TOKEN[:-1])

    def test_plaintext(self):
        self.start(False)
        self.post(ACTOR, 403)

    def test_service_only_and_strict_body(self):
        self.start()
        self.post(ACTOR, 403, ROOT)
        self.post({}, 403, path='/api/state')
        for body in [dict(org_id='100'), dict(ACTOR, user_id=11), dict(ACTOR, employee_id='e'),
                     dict(ACTOR, key_sha256='a'*64), dict(ACTOR, employee_id='e', key_sha256='A'*64),
                     dict(ACTOR, apiKey='invalid'), '{"org_id":"100","user_id":"12","user_id":"11"}']:
            self.post(body, 400)
        self.post(dict(ACTOR, org_id='200'), 403)
        self.post(dict(ACTOR, user_id=self.owner), 403)
        self.assertEqual(self.post(ACTOR, 200), {'employees':[]})
        self.org.store.enable(self.t, False)
        self.post(ACTOR, 403)

    def test_directory(self):
        self.start()
        with self.fleet.transaction() as db:
            for name,tenant,owner,state,grant in [('a',self.t,self.other,'running','granted'),
                    ('b','foreign',self.owner,'running','granted'), ('c',self.t,self.owner,'paused','granted'),
                    ('d',self.t,self.owner,'retired','granted'), ('e',self.t,self.owner,'pending','granted'),
                    ('f',self.t,self.owner,'running','pending')]:
                db.execute('INSERT INTO slots VALUES(?,?,?,?,?,?,?)', (name,tenant,owner,name,
                           json.dumps(dict(name=name,role='hidden')),state,grant))
        self.assertEqual(self.post(ACTOR, 200), {'employees':[dict(id='a',name='a')]})
        self.org.dispatch(ROOT, 'bindWey', dict(tenantId=self.t,id=self.other,orgId='',userId=''))
        self.assertEqual(self.post(ACTOR, 200), {'employees':[]})

    def test_worker(self):
        self.start()
        wrap = self.data/'wrap'
        wrap.write_bytes(os.urandom(32))
        helper = self.data/'grant16.mjs'
        helper.write_text(Path(__file__).with_name('grant16.mjs').read_text(encoding='utf8').replace(
            '/run/secrets/de_slot_wrap', wrap.as_posix()), encoding='utf8')
        self.enterContext(patch('provider16.COMMAND', ['node', str(helper)]))
        raw = 'synthetic-model-key'
        e = self.provider.reserve(self.t, self.owner, dict(name='Bot',role='hidden',modelName=MODEL,
                                  weyEndpoint=URL), {'one'}, raw)
        query = dict(ACTOR, employee_id=e, key_sha256=hashlib.sha256(raw.encode()).hexdigest())
        self.fleet.change(self.t,e,'pending','running')
        self.assertEqual(self.post(query, 200), {'employees':[dict(id=e,name='Bot')]})
        for change in [dict(user_id='12'), dict(user_id='99'), dict(org_id='200'), dict(employee_id='missing'),
                       dict(key_sha256='0'*64)]:
            self.post(dict(query, **change), 403)
        self.fleet.change(self.t,e,'running','paused')
        self.post(query, 403)
        self.fleet.change(self.t,e,'paused','running')
        self.fleet.model(self.t,e,'pending')
        self.post(query, 403)
        self.fleet.model(self.t,e,'revoked')
        self.post(query, 403)
        self.fleet.model(self.t,e,'granted')
        self.fleet.change(self.t,e,'paused','running')
        self.assertEqual(self.post(query, 200), {'employees':[dict(id=e,name='Bot')]})
        with self.fleet.transaction() as db:
            db.execute('UPDATE employee_grants16 SET fingerprint=?', ('1'*64,))
        self.post(query, 403)
        self.org.dispatch(ROOT,'setMember',dict(tenantId=self.t,id=self.owner,active=False))
        self.post(ACTOR, 403)
