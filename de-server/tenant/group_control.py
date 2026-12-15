"""Only current, explicitly requested membership observations. No cache and no worker activation."""
import json,re,secrets,socket,threading
from store import Problem,canon,ident,need


def binding(value):
    need(type(value) is dict and set(value)=={'target','revision','digest','public','computer','assignment'},400,'GROUP_BINDING')
    t=value['target'];need(type(t) is dict and set(t)=={'tenant','workspace','employee','host','instance'},400,'GROUP_BINDING')
    for s in [*t.values(),value['computer'],value['assignment']]:ident(s)
    need(type(value['revision']) is int and 0<value['revision']<2**53 and all(type(value[k]) is str and re.fullmatch('[a-f0-9]{64}',value[k]) for k in ('digest','public')),400,'GROUP_BINDING');return json.loads(canon(value))


def read_line(sock,limit):
    raw=bytearray()
    while len(raw)<=limit and (not raw or raw[-1]!=10):
        part=sock.recv(1);need(part,503,'GROUP_CHANNEL_LOST');raw+=part
    need(len(raw)<=limit and raw.endswith(b'\n'),503,'GROUP_CHANNEL_LOST');return json.loads(raw)

class LocalChannel:
    """Supervisor-inherited connected socket. No browser endpoint, files, credentials or stdout replay."""
    def __init__(self,link,expected):
        need(link.family==socket.AF_UNIX and link.type==socket.SOCK_STREAM,400,'GROUP_CHANNEL');link.getpeername();link.settimeout(16);self.link=link;self.binding=binding(expected);self.lock=threading.Lock();self.ready=True
    def check(self,group):
        ident(group)
        if not self.lock.acquire(False):raise OSError('BUSY')
        try:
            if not self.ready:raise OSError('CLOSED')
            nonce=secrets.token_hex(16);self.link.sendall(canon(dict(nonce=nonce,group=group)).encode()+b'\n');reply=read_line(self.link,2304)
            need(type(reply) is dict and set(reply)=={'nonce','receipt'} and reply['nonce']==nonce,503,'GROUP_CHANNEL_LOST');return reply['receipt']
        except (OSError,ValueError):
            self.ready=False;self.link.close();raise
        finally:self.lock.release()

def installed_binding(delivery,db,actor,org,emp,pin,rev,room=None):
    cfg=delivery._candidate(db,actor,org,emp,pin);need(rev==cfg['revision'] and (room in cfg['profile']['groups'] if room else bool(cfg['profile']['groups'])),409,'GROUP_CHECK_NOT_READY')
    target=delivery.target_identity(org,emp,cfg);row=db.execute('''SELECT reg.target,reg.public,reg.username,j.observed,entry.computer,entry.room,a.binding_sha FROM profile_jobs j
      JOIN profile_targets reg USING(org,employee) JOIN profile_check_anchors a ON (a.org,a.employee,a.rev,a.sha)=(j.org,j.employee,j.rev,j.sha)
      JOIN runtime_entries entry ON (entry.org,entry.employee,entry.digest)=(j.org,j.employee,j.sha)
      WHERE j.org=? AND j.employee=? AND j.rev=? AND j.sha=? AND j.state='config_installed' ''',(org,emp,rev,pin)).fetchone()
    need(row and row['target']==canon(target) and row['binding_sha']==delivery._binding_pin(db,org,emp,rev,pin,row) and row['observed']==canon(delivery._install_facts(cfg,target)),409,'GROUP_CHECK_NOT_READY')
    need(row['room'] not in cfg['profile']['groups'] and delivery.store.row(db,org,emp)['profile']==canon(cfg['profile']),409,'GROUP_CHECK_NOT_READY')
    return dict(target=target,public=row['public'],revision=rev,digest=pin,computer=row['computer'])

class GroupControl:
    def __init__(self,delivery,channel):self.d=delivery;self.s=delivery.store;self.channel=channel
    def _context(self,db,actor,org,emp,pin,rev,room=None):
        need(self.channel and self.channel.ready,409,'GROUP_CHECK_NOT_READY')
        original=installed_binding(self.d,db,actor,org,emp,pin,rev,room);b=binding(self.channel.binding)
        need(all(b[k]==v for k,v in original.items()),409,'GROUP_CHECK_NOT_READY');return b
    def available(self,actor,org,emp,pin,rev):
        if not self.channel or not pin:return False
        try:
            with self.s.tx() as db:self._context(db,actor,org,emp,pin,rev)
        except Problem:return False
        return True
    def check(self,actor,org,emp,body):
        with self.s.tx() as db:
            self.s.scope(db,actor,org,True);need(set(body)=={'digest','revision','group'} and type(body['revision']) is int and 0<body['revision']<2**53,400,'INVALID_BODY');group=ident(body['group']);args=actor,org,emp,body['digest'],body['revision'],group;b=self._context(db,*args)
        expected={k:v for k,v in b.items() if k!='public'}|dict(format='de-member-observation/1',group=group,membership='confirmed')
        try:
            receipt=self.channel.check(group);ok=type(receipt) is dict and canon(receipt)==canon(expected)
        except (OSError,ValueError,TypeError,RecursionError):ok=False
        with self.s.tx() as db:
            self.s.scope(db,actor,org,True)
            # A disconnected observer cannot publish a positive. Recheck the current deployment
            # even on a negative; a revoked role must not receive a stale scoped result.
            if self.channel.ready:need(self._context(db,*args)==b,409,'GROUP_CHECK_NOT_READY')
            else:ok=False
        return dict(body,membership='confirmed' if ok else 'unconfirmed')
