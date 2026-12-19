"""Isolated DE-Server registration tests, signed with ephemeral Ed25519 keys."""
import json,os,subprocess,threading,tempfile,unittest,ssl,shutil
from http.client import HTTPSConnection
from pathlib import Path
from unittest.mock import patch
from console16 import serve

class NodeFixture(unittest.TestCase):
    def setUp(self):
        self.folder=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ,DE_IM_URL='http://im',DE_SLOTS='http://worker1:8080'))
        self.cert=self.folder/'cert.pem';self.key=self.folder/'key.pem'
        subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=localhost','-addext','subjectAltName=IP:127.0.0.1','-keyout',self.key,'-out',self.cert],check=True,stderr=subprocess.DEVNULL)
        self.ctx=ssl.create_default_context(cafile=str(self.cert))
        self.boot()
        self.addCleanup(self.stop)
        self.a=self.api('createTenant',{'name':'A'})['id'];self.b=self.api('createTenant',{'name':'B'})['id']
        self.inv=self.api('nodeInvite',dict(tenantId=self.a,name='Linux-01'))
        self.node=self.inv['nodeId']
        self.secret=self.inv['token']
        self.reg=dict(tenantId=self.a,nodeId=self.node,token=self.secret,requestId='b'*32)
        self.msg=dict(tenantId=self.a,nodeId=self.node,seq=1,report=dict(hostname='qa',ip='',os='Linux',kernel='6.1',arch='amd64',version='test',dockerStatus='unavailable',dockerVersion='',cpuCount=2,cpuPercent=10.5,memoryTotal=100,memoryAvailable=45,diskTotal=100,diskAvailable=90,uptime=3))
        self.reg['publicKey']=self.sign(None)

    def sign(self,data):
        script="""const fs=require('fs'),c=require('crypto');const file='sign.pem';if(!fs.existsSync(file))fs.writeFileSync(file,c.generateKeyPairSync('ed25519').privateKey.export({format:'pem',type:'pkcs8'}));const key=fs.readFileSync(file),body=fs.readFileSync(0);console.log((body.length?c.sign(null,body,key):c.createPublicKey(key).export({type:'spki',format:'der'}).subarray(-32)).toString('base64'))"""
        return subprocess.check_output([shutil.which('node'),'-e',script],input=data or b'',cwd=self.folder).decode().strip()

    def boot(self):
        self.s=serve(('127.0.0.1',0),self.folder,'fixture-root',lambda _:None)
        tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);tls.load_cert_chain(self.cert,self.key)
        self.s.socket=tls.wrap_socket(self.s.socket,server_side=True)
        self.thread=threading.Thread(target=self.s.serve_forever,args=(.02,),daemon=True);self.thread.start()

    def stop(self):
        self.s.shutdown();self.s.server_close();self.thread.join()

    def api(self,op,body,expected=200,signature=None):
        raw=json.dumps(body).encode();node=op.startswith('node/')
        headers={'Content-Type':'application/json'}
        if not node:headers['Authorization']='Bearer fixture-root'
        if op in ('node/report','node/recover'):headers['X-Node-Signature']=signature or self.sign(raw)
        conn=HTTPSConnection('127.0.0.1',self.s.server_port,context=self.ctx,timeout=6)
        try:
            conn.request('POST',('/' if node else '/api/')+op,raw,headers)
            r=conn.getresponse();data=json.load(r);self.assertEqual(r.status,expected,(op,data.get('error')));return data
        finally:conn.close()

    def nodes(self,t):return self.api('nodeList',dict(tenantId=t))['nodes']


class Nodes(NodeFixture):
    def test_report_restart_and_offline(self):
        self.assertEqual(self.nodes(self.a)[0]['status'],'pending')
        self.api('node/register',self.reg);self.api('node/register',self.reg)
        self.api('node/register',dict(self.reg,requestId='c'*32),403)
        self.api('node/report',self.msg,403,'AAAA');self.api('node/report',self.msg)
        self.api('node/report',self.msg,409)
        self.stop();self.boot();rows=self.nodes(self.a);self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['report'],self.msg['report']);self.assertNotIn(self.secret,str(rows))
        with patch('nodes20.now',return_value=rows[0]['lastSeen']+46):self.assertEqual(self.nodes(self.a)[0]['status'],'offline')
        self.api('node/report',dict(self.msg,seq=2));self.assertEqual(self.nodes(self.a)[0]['status'],'online')

    def test_tenant_revoke(self):
        self.api('node/register',dict(self.reg,tenantId=self.b),403);self.api('node/register',self.reg)
        self.api('node/report',dict(self.msg,tenantId=self.b),403)
        self.assertEqual(self.nodes(self.b),[])
        self.api('nodeRevoke',dict(tenantId=self.b,nodeId=self.node),404)
        self.api('nodeRevoke',dict(tenantId=self.a,nodeId=self.node));self.api('node/report',self.msg,403)
        self.api('node/register',self.reg,403);self.assertEqual(self.nodes(self.a)[0]['status'],'revoked')

    def test_expired(self):
        with patch('nodes20.now',return_value=self.inv['expiresAt']+1):
            self.api('node/register',self.reg,403)
            self.api('node/recover',dict(tenantId=self.a,nodeId=self.node,requestId=self.reg['requestId']),403)
            self.assertEqual(self.nodes(self.a)[0]['status'],'expired')

    def test_invalid_report(self):
        self.api('node/register',self.reg)
        for bad in (dict(memoryAvailable=101),dict(cpuPercent=True),dict(token='forbidden'),dict(ip='bad')):
            self.api('node/report',dict(self.msg,report=dict(self.msg['report'],**bad)),400)
        self.assertEqual(self.nodes(self.a)[0]['seq'],0)
        self.api('node/report',self.msg)

    def test_signed_recovery_only_for_bound_key(self):
        proof=dict(tenantId=self.a,nodeId=self.node,requestId=self.reg['requestId'])
        self.api('node/recover',proof,403)
        self.api('node/register',self.reg)
        self.stop();self.boot()
        with patch('nodes20.now',return_value=self.inv['expiresAt']+1):
            before=self.nodes(self.a)
            self.api('node/register',self.reg,403)
            self.api('node/recover',dict(proof,tenantId=self.b),403)
            self.api('node/recover',dict(proof,requestId='c'*32),403)
            self.api('node/recover',dict(proof,token=self.secret),400)
            self.api('node/recover',proof,403,self.sign(b'wrong body'))
            self.assertEqual(self.api('node/recover',proof),dict(ok=True,nodeId=self.node))
            self.assertEqual(self.nodes(self.a),before)
            self.assertEqual(self.api('node/report',self.msg),dict(ok=True,nodeId=self.node,seq=1))
            self.api('nodeRevoke',dict(tenantId=self.a,nodeId=self.node))
            self.api('node/recover',proof,403)
