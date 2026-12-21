import http.client as http
import json
import ssl
from urllib.parse import urlsplit, parse_qs

origin = 'https://de.weytoken.com'
ctx = ssl.create_default_context(cafile='web/ca')

def request(path, body=None):
    conn = http.HTTPSConnection('127.0.0.1', 19443, context=ctx, timeout=12)
    conn.request('GET' if body is None else 'POST', path, None if body is None else json.dumps(body),
                 {'Host':'de.weytoken.com','Origin':origin,'Content-Type':'application/json'})
    response = conn.getresponse()
    payload = response.read()
    conn.close()
    print(path, response.status)
    return response.status, payload

assert request('/admin')[0]==308
assert b'/admin/api/' in request('/admin/')[1]
assert request('/')[0]==200
assert request('/health')[0]==200
assert request('/api/auth/me')[0]==401
assert request('/node/report',{})[0]==404
assert request('/admin/node/report',{})[0]==404
code,data=request('/sso/start',{'client':'web'})
assert code==200
url=urlsplit(json.loads(data)['url'])
assert (url.scheme,url.netloc,url.path)==('https','api.weytoken.com','/client/authorize')
args=parse_qs(url.query)
assert args['redirect_uri']==[origin+'/sso/callback'] and args['client_id']==['weyai-im-web']
print('PASS web PKCE launch, not an authenticated exchange')
