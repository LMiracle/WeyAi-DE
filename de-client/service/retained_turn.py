"""Store one unmodified, bounded v4 text-session leaf with a confirmed native DM anchor.
Local worker state only. Reading this store never opens DSH, sends a message, or grants access.
"""
from hashlib import sha256
import json,os,re,stat
from pathlib import Path

MAX_FILE=1024*1024
MAX_TOTAL=4*1024*1024
MAX_COUNT=128
ID=re.compile(r'[A-Za-z0-9_.:-]{1,160}');HEX=re.compile(r'[0-9a-f]{64}')
# Physical rows seen in the pinned, tools-disabled single-turn profile. Unknown rows
# may represent effects or new private data; do not persist their payload by default.
ALLOWED=frozenset('agent/inbox/spliced turn/start step/start system/message user/message request/header request/context session/title assistant/message step/end turn/end'.split())
class Refused(ValueError):pass

def need(v,c):
    if not v:raise Refused(c)

def unique(pairs):
    need(len(dict(pairs))==len(pairs),'RETENTION_JSON');return dict(pairs)

def secret_free(value,private):
    if isinstance(value,str):return not any(s and s in value for s in private)
    if isinstance(value,list):return all(secret_free(i,private) for i in value)
    if isinstance(value,dict):return all(k.casefold() not in {'authorization','api_key','apikey','device_token','access_token','cookie','set-cookie','password','client_secret'} and secret_free(k,private) and secret_free(v,private) for k,v in value.items())
    return True

def capture(home,binding,proof,question,answer,private):
    try:
        t,_,room,_=json.loads(binding);sid='de-'+sha256(json.dumps([t['tenant'],t['employee'],room],ensure_ascii=False,separators=(',',':')).encode()).hexdigest()[:24]
        need(proof['finish']=='completed' and type(proof['sdk_exit']) is int and proof['sdk_exit']==0 and type(proof['model_requests']) is int and proof['model_requests']==1 and proof['session']==sid and ID.fullmatch(proof['message_id']),'RETENTION_SCOPE')
        cwd=home.as_posix();need(home.resolve(strict=True)==home and re.fullmatch(r'[A-Za-z0-9_./:\-]+',cwd),'RETENTION_HOME');slug=re.sub(r'[/\\:]+','-',cwd).lstrip('-')[:251];p=home/'dsh'/'sessions'/('--'+slug+'--')/sid/'session.v4.jsonl';need(p.resolve(strict=True)==p and {x.name for x in p.parent.iterdir()} in ({p.name},{p.name,'session.lock'}),'RETENTION_LEAF');s=p.lstat();need(stat.S_ISREG(s.st_mode) and s.st_nlink==1 and 0<s.st_size<=MAX_FILE,'RETENTION_LEAF');fd=os.open(p,os.O_RDONLY|getattr(os,'O_NOFOLLOW',0)|getattr(os,'O_NONBLOCK',0)|getattr(os,'O_BINARY',0))
        with os.fdopen(fd,'rb') as f:
            need(os.path.samestat(s,os.fstat(f.fileno())),'RETENTION_LEAF');raw=f.read(MAX_FILE+1)
        need(len(raw)==s.st_size and raw.endswith(b'\n'),'RETENTION_SIZE');rows=raw.split(b'\n')[:-1];need(0<len(rows)<=512 and all(0<len(x)<=262144 for x in rows),'RETENTION_SIZE');head,*events=[json.loads(x.decode('utf8'),object_pairs_hook=unique) for x in rows];need(head['type']=='session' and head['version']==4 and head['id']==sid and head['cwd']==cwd and head['isSeeded'] is False and head.get('origin') is None and head.get('parentSession') is None,'RETENTION_HEADER');need(secret_free(head,private),'RETENTION_PRIVATE');trace=[]
        for e in events:
            kind=e['type'];data=e['data'];need(kind in ALLOWED and isinstance(data,dict) and secret_free(e,private),'RETENTION_PRIVATE_OR_UNKNOWN');
            if kind=='turn/start':need(data['turn']==1,'RETENTION_TURN');trace.append('start')
            if kind=='user/message' and data['source']['kind']=='user':need(data['role']=='user' and data['id']==proof['message_id'] and data['content']==[{'type':'text','text':question}],'RETENTION_USER');trace.append('user')
            if kind=='assistant/message':
                msg=data['message'];blocks=msg['content'];need(data['turn']==1 and msg['role']=='assistant' and type(blocks) is list and blocks and all(x['type']=='text' for x in blocks) and ''.join(x['text'] for x in blocks).strip()==answer,'RETENTION_ANSWER');trace.append('assistant')
            if kind=='turn/end':need(data['turn']==1 and data['reason']['kind']=='completed','RETENTION_TURN');trace.append('end')
        need(trace==['start','user','assistant','end'],'RETENTION_TURN');return raw
    except Refused:raise
    except (KeyError,OSError,TypeError,AttributeError,ValueError,RecursionError):raise Refused('RETENTION_INPUT') from None

def setup(db):
    db.execute('CREATE TABLE IF NOT EXISTS kept_turns(origin TEXT PRIMARY KEY,reply TEXT NOT NULL UNIQUE,seq INTEGER NOT NULL UNIQUE,binding TEXT NOT NULL,profile TEXT NOT NULL,digest TEXT NOT NULL,body BLOB NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS retention_status(k INTEGER PRIMARY KEY CHECK(k=1),origin TEXT NOT NULL,reply TEXT NOT NULL,state TEXT NOT NULL)')

def confirm(db,binding,profile,origin,reply,seq,raw,unavailable=None):
    # Caller owns one transaction for the already observed IM send + local progress.
    need(db.execute('SELECT binding FROM scope WHERE k=1').fetchall()==[(binding,)] and HEX.fullmatch(profile) and all(ID.fullmatch(i) for i in (origin,reply)) and origin!=reply and type(seq) is int and seq>0 and db.execute('SELECT id FROM claims WHERE id=?',(origin,)).fetchone()==(origin,), 'RETENTION_SCOPE')
    anchor=db.execute('SELECT id,seq FROM anchor WHERE k=1').fetchone();need(not anchor or seq>anchor[1],'RETENTION_SEQUENCE');need(not db.execute('SELECT 1 FROM kept_turns WHERE origin=? OR reply=?',(origin,reply)).fetchone(),'RETENTION_DUPLICATE');state=unavailable or 'retained';need((raw is None and unavailable=='RETENTION_UNAVAILABLE') or (type(raw) is bytes and 0<len(raw)<=MAX_FILE and unavailable is None),'RETENTION_INPUT')
    if raw is not None:
        n,total=db.execute('SELECT count(*),coalesce(sum(length(body)),0) FROM kept_turns').fetchone()
        if n>=MAX_COUNT or total+len(raw)>MAX_TOTAL:state='RETENTION_LIMIT'
        else:db.execute('INSERT INTO kept_turns VALUES(?,?,?,?,?,?,?)',(origin,reply,seq,binding,profile,sha256(raw).hexdigest(),raw))
    db.execute('INSERT OR REPLACE INTO anchor VALUES(1,?,?)',(reply,seq));db.execute('INSERT OR REPLACE INTO retention_status VALUES(1,?,?,?)',(origin,reply,state));return state

def check_existing(db,binding,profile):
    """Read-only admission before setup/IM on a previously created private workspace.
    A claim alone may represent an uncertain send. Keep it, never reconstruct or replay it.
    Caller serializes worker ownership with worker.lock and supplies a stable DB transaction.
    """
    import sqlite3
    code='WORKSPACE_UNCONFIRMED'
    try:
        tables={r[0] for r in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        need({'scope','claims','anchor','retention_status','kept_turns'}<=tables,code)
        need(db.execute('SELECT k,binding FROM scope').fetchall()==[(1,binding)] and HEX.fullmatch(profile),code)
        status=db.execute('SELECT k,origin,reply,state FROM retention_status LIMIT 2').fetchall()
        anchors=db.execute('SELECT k,id,seq FROM anchor LIMIT 2').fetchall()
        if not status:
            need(not anchors and db.execute('SELECT 1 FROM kept_turns LIMIT 1').fetchone() is None,code)
            return None
        need(len(status)==len(anchors)==1,code);k,origin,reply,outcome=status[0];n,mid,seq=anchors[0]
        need(k==n==1 and all(isinstance(v,str) and ID.fullmatch(v) for v in (origin,reply)) and origin!=reply==mid and type(seq) is int and seq>0,code)
        need(db.execute('SELECT id FROM claims WHERE id=?',(origin,)).fetchall()==[(origin,)],code)
        if outcome in ('RETENTION_LIMIT','RETENTION_UNAVAILABLE'):
            need(not db.execute('SELECT 1 FROM kept_turns WHERE origin=? OR reply=? OR seq=? LIMIT 1',(origin,reply,seq)).fetchone(),code);return None
        need(outcome=='retained',code);found=latest(db,binding,profile);need(found and (found['origin'],found['reply'],found['sequence'])==(origin,reply,seq),code);return found
    except (sqlite3.Error,ValueError,TypeError,KeyError):raise Refused(code) from None

def latest(db,binding,profile):
    need(db.execute('SELECT binding FROM scope WHERE k=1').fetchall()==[(binding,)],'RETENTION_SCOPE');row=db.execute('SELECT s.origin,s.reply,s.state,a.seq FROM retention_status s JOIN anchor a ON a.k=s.k AND a.id=s.reply WHERE s.k=1').fetchone()
    if row is None or row[2]!='retained':return None
    origin,reply,_,seq=row;row=db.execute('SELECT binding,profile,digest,length(body) FROM kept_turns WHERE origin=? AND reply=? AND seq=?',(origin,reply,seq)).fetchone();need(row is not None and row[0]==binding and row[1]==profile and 0<row[3]<=MAX_FILE,'RETENTION_BINDING');raw=db.execute('SELECT body FROM kept_turns WHERE origin=?',(origin,)).fetchone()[0];need(isinstance(raw,bytes) and sha256(raw).hexdigest()==row[2],'RETENTION_CHANGED');return dict(origin=origin,reply=reply,sequence=seq,sha256=row[2],bytes=len(raw))
