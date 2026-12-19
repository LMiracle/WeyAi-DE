"""Authorization-code + S256 broker. No provider tokens or user-selected identity in IM."""
import base64,hashlib,hmac,json,os,re,secrets,threading,time
from http.client import HTTPSConnection,HTTPConnection
from contextlib import closing
from urllib.parse import urlencode,parse_qsl,urlsplit

ISSUER='https://api.weytoken.com'
ORIGIN=os.getenv('DE_IM_WEB_ORIGIN','http://127.0.0.1:18672')
DESKTOP='http://127.0.0.1:18672/sso/desktop'
if ORIGIN!='http://127.0.0.1:18672' and not re.fullmatch(r'https://[A-Za-z0-9.-]+(:[0-9]+)?',ORIGIN):raise RuntimeError('IM_ORIGIN')

def exchange(payload):
    with closing(HTTPSConnection('api.weytoken.com',timeout=15)) as conn:
        conn.request('POST','/api/client/v1/im/exchange',json.dumps(payload),{'Content-Type':'application/json'})
        response=conn.getresponse()
        if response.status!=200:raise ValueError('EXCHANGE_FAILED')
        return json.loads(response.read(8192))

def bearer(subject,revision,op):
    key=os.environ['DE_IM_SIGNING_KEY']
    if len(key)<32:raise ValueError('SSO_DISABLED')
    msg=f'{subject}.{revision}.{int(time.time())}'
    return 'Bearer '+msg+'.'+hmac.new(key.encode(),(msg+'.'+op).encode(),'sha256').hexdigest()

def lookup(subject):
    with closing(HTTPConnection('im',8080,timeout=8)) as conn:
        conn.request('POST','/member/me','{}',{'Content-Type':'application/json','Authorization':bearer(subject,'init','me')})
        res=conn.getresponse()
        if res.status!=200:raise ValueError('NOT_BOUND' if res.status==403 else 'IM_UNAVAILABLE')
        return json.loads(res.read(1024))['revision']

class Broker:
    def __init__(self):
        self.lock=threading.Lock()
        self.flows={};self.sessions={}

    def prune(self):
        now=time.monotonic()
        self.flows={k:v for k,v in self.flows.items() if v['end']>now}
        self.sessions={k:v for k,v in self.sessions.items() if v[0]>now}

    def start(self,client,*,relay=False):
        if relay and client!='desktop':raise ValueError('INVALID_CLIENT')
        if client not in ('web','desktop'):raise ValueError('INVALID_CLIENT')
        verifier=secrets.token_urlsafe(48);state=secrets.token_urlsafe(32);nonce=secrets.token_urlsafe(32)
        challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
        payload=dict(client_id='weyai-im-'+client,redirect_uri=DESKTOP if client=='desktop' else ORIGIN+'/sso/callback')
        url=ISSUER+'/client/authorize?'+urlencode(dict(payload,state=state,scope_hint='organization',code_challenge=challenge,code_challenge_method='S256',device_name='DE-IM '+client))
        with self.lock:
            self.prune()
            if len(self.flows)>=256:raise ValueError('BUSY')
            self.flows[nonce]=dict(state=state,relay=relay,end=time.monotonic()+300,payload=dict(payload,code_verifier=verifier))
        return dict(url=url,nonce=nonce)

    def callback(self,path,query,*,nonce=None):
        pairs=parse_qsl(query,keep_blank_values=True,max_num_fields=8);params=dict(pairs)
        if len(pairs)!=len(params) or not params.get('state'):return False
        with self.lock:
            self.prune()
            flow=next((v for v in self.flows.values() if v['state']==params['state']),None)
            if not flow or urlsplit(flow['payload']['redirect_uri']).path!=path:return False
            if flow['relay']:
                if not isinstance(nonce,str) or self.flows.get(nonce) is not flow:return False
            elif nonce is not None:return False
            flow['state']=None
        try:
            if 'error' in params or not params.get('code'):raise ValueError('DENIED')
            data=exchange(dict(flow['payload'],code=params['code']))
            org,user=data['org_id'],data['user_id']
            if not all(isinstance(x,str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,79}',x) for x in (org,user)):raise ValueError('IDENTITY')
            subject=hashlib.sha256(f'wey:{org}:{user}'.encode()).hexdigest()
            revision=lookup(subject)
            with self.lock:flow['identity']=(subject,revision)
            return True
        except Exception as exc:
            with self.lock:flow['error']=str(exc) if str(exc) in ('DENIED','NOT_BOUND','IM_UNAVAILABLE') else 'EXCHANGE_FAILED'
            return False

    def poll(self,nonce):
        with self.lock:
            self.prune()
            flow=self.flows.get(nonce)
            if not flow:raise ValueError('EXPIRED')
            if 'error' in flow:
                del self.flows[nonce];raise ValueError(flow['error'])
            if 'identity' not in flow:return dict(pending=True)
            del self.flows[nonce]
            session=secrets.token_urlsafe(32)
            self.sessions[session]=(time.monotonic()+28800,*flow['identity'])
            if flow['payload']['client_id']=='weyai-im-desktop':
                return dict(session=session,memberBinding=flow['identity'][0])
            return dict(session=session)

    def authorize(self,header,op):
        with self.lock:
            self.prune()
            session=header[7:] if header.startswith('Bearer ') else ''
            if session not in self.sessions:raise ValueError('UNAUTHORIZED')
            if op=='logout':del self.sessions[session];return ''
            _,subject,revision=self.sessions[session]
            return bearer(subject,revision,op)
