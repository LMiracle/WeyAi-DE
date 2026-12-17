"""A single ordinary member's restricted DM and group view. Never expose device credentials."""
import json,secrets,threading,time
from file_im import Files,_validate,_require
from types import SimpleNamespace
from directory_store import require

OWNER='A-backup'
class Endpoint:
    closed=False
    def __init__(self,im,room):self.im=im;self.room=room
    def _member(self):return self.im._tokens[OWNER]
    def _ordinary(self,me):return [(x['id'],x['role']) for x in me['companies']]==[('A','member')]
    def _request(self,method,path,body=None):
        return self.im._api(OWNER,path,method=method,body=body,expected=202 if method=='POST' and path.endswith('/messages') else 200)
    def _safe(self,body):return not any(x in json.dumps(body) for x in self.im._tokens.values())
    def _allowed(self,method,path,query,plain):return method=='POST' and path=='/api/conversations/'+self.room+'/messages' and set(plain)=={'body','clientId'}

class Member:
    def __init__(self,co):
        self.co=co;self.im=co.im;self.files={};self.fleet=None
    def bind(self,k,binding):
        im=self.im;room=binding['direct'];im._verify_room(room,'direct',(OWNER,k))
        scoped=SimpleNamespace(dm=room,_active=True,_tokens=im._tokens,owner=im.owner,port=im.port,
            _directory=im._directory,resident_uploads=im.resident_uploads,_verify_room=im._verify_room)
        self.files[k]=Files(scoped,binding['computer'],binding['device_key'],OWNER,Endpoint(im,room),employee=k)
    def transfer(self,p):
        k=p['worker'];b=self.fleet.bindings[k];require(secrets.compare_digest(p['cap'],b['filecap']),'FILE_SCOPE')
        f=self.files[k];mid=p['mid']
        if p['files']=='incoming':return f.incoming(mid)
        require(p['files']=='deliver','FILE_OPERATION');return f.deliver(mid,p['name'],p['data'])
    def dispatch(self,op,body):
        co=self.co;im=self.im;fleet=self.fleet;k=body.get('employee')
        if op=='roster':
            return dict(people=[dict(id=i,name=r['profile']['name'],role=r['profile']['role'],status=r['status']) for i,r in fleet.records.items() if r.get('direct')])
        if not k:
            if op=='history':return dict(rows=im.view(OWNER,co.group)[-100:])
            require(op=='send' and not body.get('file'),'GROUP_TEXT_ONLY');text=body['text']
            require(type(text)==str and text.strip() and len(text.encode())<=4000,'INVALID_TEXT')
            return dict(id=im.post(OWNER,co.group,text))
        require(k in fleet.records and fleet.records[k].get('direct'),'DM_SCOPE');r=fleet.records[k];room=r['direct']
        path='/api/conversations/'+room+'/messages'
        if op in ('history','download'):
            _,rows=im._api(OWNER,path+'?limit=100')
            require(all(x['conversationId']==room and x['authorId'] in (OWNER,k) for x in rows),'DM_SCOPE')
            if op=='history':return dict(rows=[dict(id=x['id'],author=x['authorId'],body=x['body'],quote=x.get('quotedMessageId'),files=[a['name'] for a in x.get('attachments') or []]) for x in rows])
            row=next((x for x in rows if x['id']==body['mid']),None);require(row is not None,'FILE_SCOPE')
            item=_validate(row['attachments'])[body['index']];return dict(data=Files._read(SimpleNamespace(im=im),item),name=item['name'])
        require(op=='send' and r['status']=='running' and time.time()<fleet.expiry[k],'NOT_RUNNING')
        text=body['text'];require(type(text)==str and len(text.encode())<=4000,'INVALID_TEXT')
        data=dict(body=text,clientId='member-'+secrets.token_hex(16));f=self.files[k];f._auth()
        if body.get('file'):
            data['attachments']=[f._upload(body['file'])['body']];return f._send(data)['body']
        require(text.strip() and f.endpoint._safe(data),'INVALID_TEXT')
        _,result=im._api(OWNER,path,method='POST',body=data,expected=202)
        require(f._row(result['id'],OWNER)['body']==text,'DM_WRITE');return dict(id=result['id'])
