"""DE-Client fixed, private stdin reader. No listing, raw log, runtime launch or chat route.
The supervisor supplies /registration.json, /profile-slot, /state and a pinned local IM.
The caller supplies only the original message ID and their ordinary human session token.
"""
from contextlib import closing
from hashlib import sha256
from pathlib import Path
import http.client
import json
import os
import re
import sqlite3
import stat
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
import retained_turn as kept

class Unavailable(Exception):pass

def require(ok):
    if not ok:raise Unavailable()

def canon(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()
def digest(b):return sha256(b).hexdigest()
def ident(v):return type(v) is str and re.fullmatch('[A-Za-z0-9][A-Za-z0-9_-]{0,127}',v)

def _texts(raw,sid):
    require(raw.endswith(b'\n'));lines=raw.split(b'\n')[:-1];require(0<len(lines)<=512 and all(0<len(x)<=262144 for x in lines));head,*events=[json.loads(x.decode('utf8'),object_pairs_hook=kept.unique) for x in lines];require(head['type']=='session' and head['id']==sid and head['version']==4);texts={}
    for e in events:
        k=e['type'];d=e['data'];require(k in kept.ALLOWED)
        if k=='user/message' and d['source']['kind']=='user':kind='question';message=d;require(d['role']=='user')
        elif k=='assistant/message':kind='answer';message=d['message'];require(message['role']=='assistant')
        else:continue
        blocks=message['content'];require(kind not in texts and type(blocks) is list and 0<len(blocks)<=64 and all(type(x) is dict and x.get('type')=='text' and type(x.get('text')) is str for x in blocks));s=''.join(x['text'] for x in blocks);s=s.strip() if kind=='answer' else s;require(0<len(s.encode())<=4096);texts[kind]=s
    require(set(texts)=={'question','answer'});return texts

def read_turn(db,reg,owner,origin,observe):
    try:
        t=reg['target'];room=reg['room'];computer=reg['computer'];require(ident(origin) and ident(owner) and ident(room) and ident(computer) and kept.HEX.fullmatch(reg['digest']));fixed=dict(room=room,workspace=t['workspace'],employee=t['employee'],computer=computer,owner=owner,origin=origin);basis=observe(origin)
        require(type(basis) is dict and set(basis)==set(fixed)|{'reply','sequence','question_sha256','answer_sha256'} and all(basis[k]==v for k,v in fixed.items()) and ident(basis['reply']) and basis['reply']!=origin and type(basis['sequence']) is int and basis['sequence']>0 and all(kept.HEX.fullmatch(basis[k]) for k in ('question_sha256','answer_sha256')));snapshot=canon(basis)
        require(db.execute('PRAGMA query_only').fetchone()==(1,));binding=canon([t,computer,room,owner]).decode();sid='de-'+digest(canon([t['tenant'],t['employee'],room]))[:24]
        # One local snapshot: no prior/next lookup and no schema initialization on read.
        row=db.execute('SELECT r.digest,r.body FROM kept_turns r JOIN scope s ON s.k=1 AND s.binding=r.binding JOIN claims c ON c.id=r.origin WHERE r.origin=? AND r.reply=? AND r.seq=? AND r.binding=? AND r.profile=? AND length(r.body) BETWEEN 1 AND ?', (origin,basis['reply'],basis['sequence'],binding,reg['digest'],kept.MAX_FILE)).fetchone();require(row is not None and type(row[1]) is bytes and digest(row[1])==row[0]);texts=_texts(row[1],sid);require(all(digest(texts[key].encode())==basis[key+'_sha256'] for key in texts));require(canon(observe(origin))==snapshot);return dict(origin=origin,reply=basis['reply'],**texts)
    except (sqlite3.Error,KeyError,TypeError,ValueError,AttributeError,UnicodeError,OSError,RecursionError,http.client.HTTPException):raise Unavailable() from None

def main():
    import tenant_worker
    require(sys.platform=='linux' and os.getuid()==os.geteuid()!=0 and len(sys.argv)==1);cfg=Path('/registration.json');state=Path('/state');require(all(os.statvfs(p).f_flag & os.ST_RDONLY and p.resolve(strict=True)==p for p in (cfg,state,Path('/svc'))));st=cfg.stat();require(stat.S_ISREG(st.st_mode) and st.st_uid==0 and st.st_mode&0o022==0 and 0<st.st_size<=4096);reg=json.loads(cfg.read_bytes(),object_pairs_hook=kept.unique);require(set(reg)=={'target','revision','public','digest','computer','room','im_base'});u=re.fullmatch(r'http://127\.0\.0\.1:([1-9][0-9]{0,4})',reg['im_base']);require(u and int(u[1])<=65535 and ident(reg['room']) and ident(reg['target']['workspace']));uid=os.getuid();require(state.stat().st_uid==uid and state.stat().st_mode&0o077==0);p=state/'progress.sqlite';st=p.lstat();require(stat.S_ISREG(st.st_mode) and st.st_uid==uid and st.st_nlink==1 and st.st_mode&0o077==0 and p.resolve(strict=True)==p);buf=sys.stdin.buffer.read(4097);require(0<len(buf)<=4096);request=json.loads(buf.decode('utf8'),object_pairs_hook=kept.unique);require(set(request)=={'origin','member_session'} and ident(request['origin']) and re.fullmatch('[A-Za-z0-9._~-]{20,2048}',request['member_session']));owner=tenant_worker.active_profile(reg)['owner']
    def observe(mid):
        require(tenant_worker.active_profile(reg)['owner']==owner)
        with closing(http.client.HTTPConnection('127.0.0.1',int(u[1]),timeout=4)) as conn:
            conn.request('GET','/api/de-retained-dm/'+reg['room']+'/'+mid,headers={'Authorization':'Bearer '+request['member_session'],'X-Company-Id':reg['target']['workspace'],'Cache-Control':'no-store'})
            with conn.getresponse() as res:
                require(res.status==200 and res.getheader('Content-Type','').split(';')[0]=='application/json');raw=res.read(2049);require(len(raw)<=2048);return json.loads(raw.decode('utf8'),object_pairs_hook=kept.unique)
    with closing(sqlite3.connect(p.as_uri()+'?mode=ro',uri=True,timeout=2)) as db:
        db.execute('PRAGMA trusted_schema=OFF');db.execute('PRAGMA query_only=ON');return read_turn(db,reg,owner,request['origin'],observe)
if __name__=='__main__':
    try:result=main();rc=0
    except Exception:result={'error':'unavailable'};rc=2
    print(json.dumps(result,ensure_ascii=True));sys.exit(rc)
