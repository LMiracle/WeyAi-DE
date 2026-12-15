"""Non-root fixed snapshot reader. Return digests only, never launch a model or restore state."""
from pathlib import Path
from hashlib import sha256
from contextlib import closing
import json,os,re,sqlite3,stat,sys
sys.path.insert(0,str(Path(__file__).resolve().parent));import tenant_profile_receiver as profile

def need(v):
    if not v:raise ValueError('SNAPSHOT_UNVERIFIED')
def H(b):return sha256(b).hexdigest()
def data(p,maxlen,nlinks=(1,)):
    need(p.resolve(strict=True)==p and os.statvfs(p).f_flag & os.ST_RDONLY);fd=os.open(p,os.O_RDONLY|os.O_NONBLOCK|os.O_NOFOLLOW)
    with os.fdopen(fd,'rb') as f:
        s=os.fstat(f.fileno());need(stat.S_ISREG(s.st_mode) and s.st_nlink in nlinks and 0<s.st_size<=maxlen);b=f.read(maxlen+1);need(len(b)==s.st_size);return b

def read(frame):
    need(os.getuid()==os.geteuid()!=0 and all(os.statvfs(p).f_flag&os.ST_RDONLY for p in ('/profile','/snapshot','/business')));r=frame['registration'];t=r['target'];items=frame['items'];reg=dict(target=t,revision=r['revision'],public=r['slot_public'],digest=r['profile']);path=Path('/profile/registration.sqlite');need(path==path.resolve(strict=True) and set(p.name for p in path.parent.iterdir())=={'registration.sqlite',r['profile']});
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
        db.execute('PRAGMA trusted_schema=OFF');rows=db.execute('SELECT reg,active FROM seat WHERE id=1').fetchall();need(len(rows)==1 and json.loads(rows[0][0])==reg and rows[0][1]==r['profile'])
    verified=profile.readback(path.parent,reg);need(verified['files']['MEMORY.md']==r['memory'] and verified['config_sha256']==r['profile']);checked=[];business_ids=[];row_digests=[];need(len(items)==2);locator=H(profile.enc([r['decision'],t,r['room']]));root=Path('/snapshot/dsh');dbpath=Path('/business/business.sqlite');need(dbpath.resolve(strict=True)==dbpath and {x.name for x in dbpath.parent.iterdir()}=={'business.sqlite'})
    with closing(sqlite3.connect(dbpath.as_uri()+'?mode=ro',uri=True)) as db:
        db.execute('PRAGMA query_only=ON');db.execute('PRAGMA trusted_schema=OFF');need(db.execute("SELECT type FROM sqlite_schema WHERE name='followups'").fetchone()==('table',));db.execute('BEGIN');need(db.execute('SELECT count(*) FROM followups WHERE binding=?',(locator,)).fetchone()==(2,))
        for i in items:
            log=data(root/'sessions'/'--work--'/i['session']/'session.v4.jsonl',1048576);need(H(log)==i['log'] and log.endswith(b'\n'));parts=log.splitlines();need(0<len(parts)<=512 and all(0<len(x)<=262144 for x in parts));head,*es=map(json.loads,parts);need(head['type']=='session' and head['version']==4 and head['id']==i['session'] and head['cwd']=='/work' and head['isSeeded'] is False and not head.get('parentSession'));u,=[e['data'] for e in es if e['type']=='user/message' and e['data']['source']['kind']=='user'];need(u['role']=='user' and u['id']==i['message']);b,=[v for v in u['content'] if v['type']=='file'];f=b['attachment'];h=i['file'];need(set(f)=={'name','bytes','attachmentId'} and f['bytes']==i['bytes'] and f['attachmentId']=='sha256:'+h and re.fullmatch('[A-Za-z0-9][A-Za-z0-9_.-]{0,95}',f['name']));need([e['data']['reason']['kind'] for e in es if e['type']=='turn/end']==['completed'] and not any(e['type'].startswith(('tool/','tool-call/','job/','subagent/')) for e in es));a=root/'attachments/v1/files'/h[:2]/h/f['name'];c=root/'attachments/v1/file-objects'/h[:2]/h;need(c.resolve(strict=True)==c and a.samefile(c));raw=data(a,1048576,(2,));need(len(raw)==i['bytes'] and H(raw)==h);row=db.execute('SELECT recordId,ticket,attempt,binding,messageId,due,action,status FROM followups WHERE recordId=?',(i['row'],)).fetchall();need(len(row)==1 and all(type(x) is str for x in row[0]));rid,ticket,attempt,binding,msg,due,action,status=row[0];need((rid,msg,binding,action,status)==(i['row'],i['message'],locator,'sales.followup.register','needs_review'));row_digests.append(H(profile.enc(dict(recordId=rid,ticket=ticket,attempt=attempt,binding=binding,messageId=msg,due=due,action=action,status=status))));business_ids.append(rid);checked.append(dict(session=head['id'],message=u['id'],log=H(log),file=H(raw),bytes=len(raw),row=row[0][0]))
    return dict(items=checked,business_ids=business_ids,business_rows_sha256=row_digests,memory=verified['files']['MEMORY.md'],profile=verified['config_sha256'])
if __name__=='__main__':
    try:
        buf=sys.stdin.buffer.read(16385);need(0<len(buf)<=16384);out=read(json.loads(buf));print(json.dumps(out))
    except Exception:sys.exit(2)
