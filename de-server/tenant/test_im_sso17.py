import unittest,os,hashlib,base64,secrets
from unittest.mock import patch
from urllib.parse import urlsplit,parse_qs,urlencode
import im_sso17 as s

class Flows(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ,DE_IM_SIGNING_KEY=secrets.token_hex(32)))
        self.b=s.Broker()
        self.exchange=self.enterContext(patch.object(s,'exchange',return_value=dict(org_id='22',user_id='17')))
        self.lookup=self.enterContext(patch.object(s,'lookup',return_value='ab'*16))

    def test_remote_desktop_bound_to_initiator(self):
        begin=self.b.start('desktop',relay=True)
        nonce=begin['nonce'];state=parse_qs(urlsplit(begin['url']).query)['state'][0]
        query=urlencode(dict(state=state,code='fixture'))
        self.assertFalse(self.b.callback('/sso/desktop',query))
        self.assertFalse(self.b.callback('/sso/desktop',query,nonce='wrong'))
        self.assertFalse(self.b.callback('/sso/callback',query,nonce=nonce))
        self.exchange.assert_not_called()
        self.assertTrue(self.b.callback('/sso/desktop',query,nonce=nonce))
        self.assertFalse(self.b.callback('/sso/desktop',query,nonce=nonce))
        self.exchange.assert_called_once()
        result=self.b.poll(nonce)
        self.assertIn('session',result)
        self.assertEqual(result['memberBinding'],hashlib.sha256(b'wey:22:17').hexdigest())
        with self.assertRaisesRegex(ValueError,'EXPIRED'):self.b.poll(nonce)

    def test_clients(self):
        for kind in ['desktop','web']:
            begin=self.b.start(kind);q=parse_qs(urlsplit(begin['url']).query);nonce=begin['nonce']
            self.assertEqual(q['client_id'],['weyai-im-'+kind]);self.assertTrue(self.b.poll(nonce)['pending'])
            path=urlsplit(q['redirect_uri'][0]).path
            params=urlencode(dict(state=q['state'][0],code='fixture'))
            self.assertFalse(self.b.callback('/wrong',params));self.assertFalse(self.b.callback(path,params+'&state=x'))
            self.assertTrue(self.b.callback(path,params));self.assertFalse(self.b.callback(path,params))
            verifier=self.exchange.call_args.args[0]['code_verifier']
            self.assertEqual(base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('='),q['code_challenge'][0])
            self.lookup.assert_called_with(hashlib.sha256(b'wey:22:17').hexdigest())
            header='Bearer '+self.b.poll(nonce)['session']
            with self.assertRaises(ValueError):self.b.poll(nonce)
            self.assertNotEqual(self.b.authorize(header,'me'),self.b.authorize(header,'send'))
            self.b.authorize(header,'logout')
            with self.assertRaises(ValueError):self.b.authorize(header,'me')

    def test_denied(self):
        self.lookup.side_effect=ValueError('NOT_BOUND')
        for key,err in [('code','NOT_BOUND'),('error','DENIED')]:
            begin=self.b.start('web');q=parse_qs(urlsplit(begin['url']).query)
            self.assertFalse(self.b.callback('/sso/callback','state='+q['state'][0]+'&'+key+'=x'))
            with self.assertRaisesRegex(ValueError,err):self.b.poll(begin['nonce'])
        self.assertFalse(self.b.sessions)
