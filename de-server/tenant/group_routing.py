"""Group-owned routing preferences; separate from deployment identity and live room membership."""
import json,re,unicodedata
from store import Problem,canon,digest,ident,need

DEFAULT={'mode':'mentions_only','employees':[],'contactId':None}
MODES=('mentions_only','mentions_and_aliases')

def revision(value):
    need(type(value) is int and 0<=value<2**53-1,400,'INVALID_REVISION');return value

def policy(p):
    need(type(p) is dict and set(p)==set(DEFAULT) and p['mode'] in MODES and type(p['employees']) is list and len(p['employees'])<=64,400,'INVALID_ROUTING');rows=[];ids=set()
    for r in p['employees']:
        need(type(r) is dict and set(r)=={'id','aliases'},400,'INVALID_ROUTING');emp=ident(r['id']);a=r['aliases'];need(emp not in ids and type(a) is list and len(a)<=8,400,'INVALID_ROUTING');ids.add(emp)
        for s in a:
            need(type(s) is str and 0<len(s)<=48 and not any(0xD800<=ord(c)<=0xDFFF for c in s) and len(s.encode('utf-16-le'))<=96 and s==s.strip()==unicodedata.normalize('NFKC',s) and not re.search(r'[@;,，；:：、"`“”「」『』]',s) and all(unicodedata.category(c)[0]!='C' for c in s),400,'INVALID_ALIAS')
        need(len(a)==len(set(a)),400,'INVALID_ALIAS');rows.append({'id':emp,'aliases':sorted(a)})
    contact=p['contactId'];need(contact is None or type(contact) is str and contact in ids,400,'INVALID_CONTACT');return dict(mode=p['mode'],contactId=contact,employees=sorted(rows,key=lambda x:x['id']))

class GroupRouting:
    def __init__(self,store):
        self.s=store
        with store.tx(True) as db:
            db.execute('CREATE TABLE IF NOT EXISTS group_route_drafts(org TEXT,room TEXT,rev INTEGER NOT NULL,policy TEXT NOT NULL,actor TEXT NOT NULL,PRIMARY KEY(org,room),FOREIGN KEY(org) REFERENCES tenants(org))')
            db.execute('CREATE TABLE IF NOT EXISTS group_route_versions(org TEXT,room TEXT,rev INTEGER NOT NULL,sha TEXT NOT NULL,body TEXT NOT NULL,actor TEXT NOT NULL,PRIMARY KEY(org,room,rev),FOREIGN KEY(org,room) REFERENCES group_route_drafts(org,room))')
    def _scope(self,db,actor,org,room):
        t=self.s.scope(db,actor,org,True);need(db.execute("SELECT 1 FROM directory WHERE org=? AND kind='group' AND id=? AND enabled=1",(org,room)).fetchone(),404,'NOT_FOUND');return t
    @staticmethod
    def _roster(db,org,room):
        rows=db.execute("""SELECT e.id,e.profile FROM employees e WHERE e.org=? AND NOT EXISTS
            (SELECT 1 FROM departures d WHERE d.org=e.org AND d.employee=e.id) ORDER BY e.id""",(org,))
        out=[]
        for r in rows:
            p=json.loads(r['profile'])
            if room in p['groups']:out.append({'id':r['id'],'name':p['name']})
        return out
    @staticmethod
    def _eligible(p,roster):need({e['id'] for e in p['employees']}<={e['id'] for e in roster},409,'ROUTING_EMPLOYEE_UNAVAILABLE')
    @staticmethod
    def _draft(db,key):
        r=db.execute('SELECT rev,policy FROM group_route_drafts WHERE org=? AND room=?',key).fetchone();return (r['rev'],policy(json.loads(r['policy']))) if r else (0,DEFAULT)
    @staticmethod
    def _latest(db,key):return db.execute('SELECT rev,sha,body FROM group_route_versions WHERE org=? AND room=? ORDER BY rev DESC LIMIT 1',key).fetchone()
    @staticmethod
    def _body(t,room,rev,p):return dict(format='de-group-routing/1',tenant=t['org'],revision=rev,mode=p['mode'],config=dict(orgId=t['workspace'],groupId=room,employees=p['employees'],contactId=p['contactId']))
    @classmethod
    def _check(cls,row,t,room):
        raw=row['body'];need(digest(raw.encode())==row['sha'],409,'ROUTING_CORRUPT')
        try:
            v=json.loads(raw);c=v['config'];p=policy(dict(mode=v['mode'],employees=c['employees'],contactId=c['contactId']));need(canon(cls._body(t,room,row['rev'],p))==raw,409,'ROUTING_CORRUPT');return p
        except (KeyError,ValueError,TypeError):raise Problem(409,'ROUTING_CORRUPT') from None
    def read(self,actor,org,room):
        key=(org,room)
        with self.s.tx() as db:
            t=self._scope(db,actor,org,room);rev,p=self._draft(db,key);r=self._latest(db,key);frozen=None
            if r:self._check(r,t,room);frozen=dict(revision=r['rev'],digest=r['sha'])
            return dict(tenant=org,workspace=t['workspace'],group=room,revision=rev,policy=p,eligible=self._roster(db,org,room),frozen=frozen)
    def save(self,actor,org,room,body):
        key=(org,room)
        with self.s.tx(True) as db:
            self._scope(db,actor,org,room);need(set(body)=={'revision','policy'},400,'INVALID_BODY');rev,prev=self._draft(db,key);need(revision(body['revision'])==rev,409,'ROUTING_CHANGED');p=policy(body['policy']);self._eligible(p,self._roster(db,org,room));
            if not rev or p!=prev:
                rev+=1;db.execute('INSERT INTO group_route_drafts VALUES(?,?,?,?,?) ON CONFLICT(org,room) DO UPDATE SET rev=excluded.rev,policy=excluded.policy,actor=excluded.actor',(*key,rev,canon(p),actor))
            return {'revision':rev}
    def freeze(self,actor,org,room,body):
        key=(org,room)
        with self.s.tx(True) as db:
            t=self._scope(db,actor,org,room);need(set(body)=={'revision'},400,'INVALID_BODY');rev,p=self._draft(db,key);need(revision(body['revision'])==rev and rev>0,409,'ROUTING_CHANGED');self._eligible(p,self._roster(db,org,room));raw=canon(self._body(t,room,rev,p));pin=digest(raw.encode());old=self._latest(db,key)
            if old:self._check(old,t,room);need(old['rev']<rev or (old['rev']==rev and old['body']==raw),409,'ROUTING_CORRUPT')
            db.execute('INSERT OR IGNORE INTO group_route_versions VALUES(?,?,?,?,?,?)',(*key,rev,pin,raw,actor));return dict(revision=rev,digest=pin)
    def candidate(self,actor,org,room,pin):
        with self.s.tx() as db:
            t=self._scope(db,actor,org,room);r=self._latest(db,(org,room));need(r and r['sha']==pin,409,'ROUTING_CHANGED');p=self._check(r,t,room);self._eligible(p,self._roster(db,org,room));return r['body'].encode()
