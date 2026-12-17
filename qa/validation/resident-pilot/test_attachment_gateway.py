import base64
import io
import json
from http.client import HTTPConnection
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import Mock

sys.path.insert(0,str(Path(__file__).resolve().parents[3]/'de-server/resident'))
import installed
from sales_member import web

LIMIT=2*1024*1024
URL='/uploads/attachments/'+'a'*32+'.csv'
MIME='multipart/form-data; boundary=abc'

def multipart(data):
    return (b'--abc\r\nContent-Disposition: form-data; name="file"; filename="x.csv"\r\n'
            b'Content-Type: text/csv\r\n\r\n'+data+b'\r\n--abc--\r\n')

class AttachmentGateway(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.peer=Mock()
        cls.srv=cls.enterClassContext(installed.resident_entry(cls.peer,'dm'))

    def setUp(self):
        self.peer.reset_mock()
        self.peer.request.return_value=dict(status=200,body={'ok':True})

    def http(self,path,body=None,mime='application/json',**overrides):
        srv=self.srv
        headers={'Cookie':srv.session_key+'='+srv.cookie,'Sec-Fetch-Site':'same-origin'}
        if path.startswith('/api/'):
            headers.update(Authorization='Bearer '+web.MARKER,Origin=srv.origin)
        if body is not None:headers['Content-Type']=mime
        headers.update(overrides)
        c=HTTPConnection(srv.hostport,timeout=8)
        try:
            c.request('POST' if body is not None else 'GET',path,body,headers)
            res=c.getresponse()
            return res.status,res.read(),res.headers
        finally:c.close()

    def test_multipart_and_windows_wire(self):
        raw=multipart(b'\x00\xff'*(LIMIT//2))
        self.assertEqual(self.http('/api/uploads',raw,MIME)[0],200)
        q=self.peer.request.call_args.args[0]
        self.assertEqual((q['member'],q['mime'],base64.b64decode(q['binary'])),('A-backup',MIME,raw))
        peer=installed.ResidentPrivate.__new__(installed.ResidentPrivate)
        peer.lock=threading.Lock();peer.broken=False;peer.proc=Mock();peer.proc.poll.return_value=None
        peer.proc.stdin=io.BytesIO();peer.receive=Mock()
        with installed.ExitStack() as stack:
            peer.configure_frames(stack)
            peer.request(q)
        self.assertEqual(json.loads(peer.proc.stdin.getvalue()),q)
        self.assertLess(len(peer.proc.stdin.getvalue()),peer.output_limit)

    def test_native_json_upload_and_reply(self):
        self.peer.request.return_value=dict(status=403,body={'error':'denied'})
        self.assertEqual(self.http('/api/uploads/capabilities')[0],403)
        self.peer.request.return_value=dict(status=200,body=dict(maxBytes=LIMIT,allowedMimes=[],presignSupported=False))
        code,raw,_=self.http('/api/uploads/capabilities')
        self.assertEqual(code,200)
        caps=json.loads(raw)
        self.assertFalse(caps['presignSupported']);self.assertEqual(caps['maxBytes'],LIMIT)
        data=dict(name='x.csv',mime='text/csv',dataBase64=base64.b64encode(b'x'*LIMIT).decode())
        self.assertEqual(self.http('/api/uploads',json.dumps(data))[0],200)
        self.assertEqual(self.peer.request.call_args.args[0]['body'],data)
        msg=dict(body='read',attachments=[dict(url=URL,key=URL[9:])],quotedMessageId='mid',clientId='cid')
        self.assertEqual(self.http('/api/conversations/dm/messages',json.dumps(msg))[0],200)
        self.assertEqual(self.peer.request.call_args.args[0]['body'],msg)

    def test_download(self):
        data=b'\x00\xff'*(LIMIT//2)
        self.peer.request.return_value=dict(status=200,binary=base64.b64encode(data).decode(),mime='text/csv')
        status,body,h=self.http(URL)
        self.assertEqual((status,body),(200,data))
        self.assertEqual(h['Content-Type'],'text/csv');self.assertEqual(h['Content-Disposition'],'attachment')
        self.assertEqual(h['X-Content-Type-Options'],'nosniff')
        self.assertEqual(self.peer.request.call_args.args[0]['target'],URL)
        self.peer.request.return_value=dict(status=404,body={'error':'hidden'})
        self.assertEqual(self.http(URL)[0],404)
        for binary in ('@@',base64.b64encode(data+b'x').decode()):
            self.peer.request.return_value=dict(status=200,binary=binary,mime='text/csv')
            self.assertEqual(self.http(URL)[0],502)

    def test_chrome_form_and_download_link(self):
        try:
            from playwright.sync_api import sync_playwright
        except ModuleNotFoundError:
            self.skipTest('Run with uv run --offline --no-project --with playwright==1.66.0 python')
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel='chrome',headless=True)
            try:
                page=browser.new_page()
                page.context.add_cookies([dict(name=self.srv.session_key,value=self.srv.cookie,
                    url=self.srv.origin,httpOnly=True,sameSite='Strict')])
                page.route(self.srv.origin+'/',lambda route:route.fulfill(content_type='text/html',
                    body=f'<a href="{URL}" download="file.csv" target="_blank" rel="noopener noreferrer">file</a>'))
                page.goto(self.srv.origin+'/')
                code=page.evaluate('''async marker=>{
                    const form=new FormData();
                    form.append('file',new File(['hello'],'file.csv',{type:'text/csv'}));
                    return (await fetch('/api/uploads',{method:'POST',body:form,
                        headers:{Authorization:'Bearer '+marker}})).status;
                }''',web.MARKER)
                self.assertEqual(code,200)
                self.assertIn(b'hello',base64.b64decode(self.peer.request.call_args.args[0]['binary']))
                self.peer.request.return_value=dict(status=200,binary='aGVsbG8=',mime='text/csv')
                with page.expect_download(timeout=5000) as event:
                    page.locator('a').click()
                self.assertEqual(event.value.path().read_bytes(),b'hello')
            finally:browser.close()

    def test_denials(self):
        for h in [{'Cookie':''},{'Sec-Fetch-Site':'cross-site'},{'Origin':'https://elsewhere.invalid'}]:
            self.assertEqual(self.http(URL,**h)[0],403)
        self.assertEqual(self.http('/api/uploads',multipart(b'a'),MIME,Authorization='')[0],403)
        self.assertEqual(self.http('/api/conversations/other/messages','{}')[0],403)
        self.assertEqual(self.http('/api/uploads',multipart(b'a'*(LIMIT+1)),MIME)[0],413)
        data=dict(name='x',mime='text/plain',dataBase64=base64.b64encode(b'x'*(LIMIT+1)).decode())
        self.assertEqual(self.http('/api/uploads',json.dumps(data))[0],413)
        self.peer.request.assert_not_called()

if __name__=='__main__':unittest.main()
