"""Opt-in owner-DM worker. Run only from a verified, read-only add-on; the old worker is unchanged."""
import hashlib, json, os, re, socket, sys
from pathlib import Path

ADDON=Path('/opt/weyai-de/weekly'); IMAGE=Path('/opt/weyai-de/running')
POLICY=Path('/de-deployment'); DATA=Path('/de-data'); SERVICE=Path('/opt/weyai-de/service')
APP={'weekly_engine.py','weekly_resident.py','aggregate.mjs','core.mjs','dsh.mjs'}

def need(ok,code):
    if not ok:raise ValueError(code)

def canonical(value):return json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode('utf-8')
def hashbytes(b):return hashlib.sha256(b).hexdigest()
def sid(org,emp,room):return 'de-'+hashbytes(canonical([org,emp,room]))[:24]

def history_for(rows,mid,owner,employee,recorded):
    """Use up to four confirmed exchanges immediately preceding this message, never another author's text."""
    need(isinstance(rows,list) and 1<=len(rows)<=200,'DM_HISTORY');tail=rows[-9:]
    need(len(tail)%2==1 and all(type(r) is dict and type(r.get('sequence')) is int and type(r.get('id')) is str and r.get('kind')=='text' and not (r.get('attachments') or r.get('attachment')) and type(r.get('body')) is str and 0<len(r['body'].encode())<=4096 for r in tail),'DM_HISTORY')
    need(len(set(r['id'] for r in tail))==len(tail) and all(x['sequence']<y['sequence'] for x,y in zip(tail,tail[1:])) and (tail[-1]['id'],tail[-1].get('author_id'))==(mid,owner),'DM_CHANGED')
    out=[]
    for q,a in zip(tail[:-1:2],tail[1:-1:2]):
        need(q.get('author_id')==owner and a.get('author_id')==employee and a.get('quoted_message_id')==q['id'] and recorded.get(a['id'])==(q['id'],hashbytes(q['body'].encode()),hashbytes(a['body'].encode())),'UNCONFIRMED_HISTORY')
        out.append(dict(user=q['body'],assistant=a['body']))
    return out

def pinned_root(p):
    need(p.is_absolute() and p==p.resolve(strict=True) and os.statvfs(p).f_flag & os.ST_RDONLY and p.stat().st_uid==0 and not p.stat().st_mode & 0o022,'UNTRUSTED_MOUNT')

def config(p):
    pinned_root(p);need(p.is_file() and p.stat().st_size<=8192,'CONFIG_FILE');return json.loads(p.read_bytes())

def allow(digest,target,owner,room,person):
    """Recheck the same host-approved session and revision before inference and before sending."""
    policy=config(POLICY/'seat.json');binding=config(POLICY/'binding.json');g=config(POLICY/'grants.json');actor=dict(org_id=target['tenant'],employee_id=target['employee'],instance_id=target['instance'])
    need(policy.get('base_release')==digest and policy.get('target')==target and policy.get('room')==room and policy.get('owner')==owner==person,'CONTACT_SCOPE')
    need(binding==dict(**actor,session_id=sid(actor['org_id'],actor['employee_id'],room)) and all(g.get(k)==v for k,v in actor.items()) and type(g.get('revision')) is int and g['revision']>0 and g.get('enabled') is True and g.get('datasets')==['weekly-sales'] and hashbytes(canonical(g))==policy.get('grant_sha256'),'GRANT_SCOPE');return hashbytes(canonical(policy))

def run():
    need(os.geteuid()!=0 and {n for _,n in socket.if_nameindex()}=={'lo'},'WORKER_SCOPE');os.umask(0o077)
    for p in (ADDON,IMAGE,SERVICE,POLICY,DATA):pinned_root(p)
    policy=config(POLICY/'seat.json');need(set(policy['files'])==APP,'ADDON_MEMBERS')
    for n,want in policy['files'].items():
        p=ADDON/n;pinned_root(p);need(p.stat().st_size<2*1024*1024 and hashbytes(p.read_bytes())==want,'ADDON_DIGEST')
    sys.path[:0]=[str(SERVICE),str(IMAGE/'app'),str(ADDON)];import resident,employee,weekly_engine
    import fcntl
    line=sys.stdin.buffer.readline(8193);sys.stdin.close();need(0<len(line)<=8192 and line.endswith(b'\n'),'BOOT_FRAME');boot=json.loads(line)
    need(set(boot)=={'device_token','computer','release','im_base','model_base'} and resident.ident(boot['computer']) and type(boot['device_token']) is str and 0<len(boot['device_token'])<=2048 and re.fullmatch('[0-9a-f]{64}',boot['release']),'BOOT_FRAME')
    for p in (resident.STATE,resident.RUN):need(p==p.resolve(strict=True) and p.stat().st_uid==os.geteuid() and not p.stat().st_mode&0o022,'STATE_SCOPE')
    lock=(resident.STATE/'resident.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);release,cfg=resident.installed(boot['release']);epoch=allow(boot['release'],release['target'],cfg['owner'],policy['room'],cfg['owner']);need(policy['target']==release['target'],'BASE_RELEASE')
    class Weekly(resident.Worker):
        def candidate(self,room):
            if room!=policy['room']:return None
            item=super().candidate(room)
            if item is None or item[1]!=cfg['owner']:return None
            try:ok=allow(self.d,self.t,cfg['owner'],room,item[1])==epoch
            except (ValueError,OSError,KeyError):ok=False
            return item if ok else None
        def answer(self,active,home,model,persona,org,emp,room,text):
            item=self.candidate(room);need(item and item[-1]==text,'ORIGIN_CHANGED');mid,user,_=item
            h=self.rows('messages',room);records={r[1]:tuple(r[2:]) for r in self.db.execute('SELECT room,reply,origin,qsha,asha FROM weekly_pair WHERE epoch=? AND room=? ORDER BY rowid DESC LIMIT 4',(epoch,room))}
            history=history_for(h,mid,user,emp,records);ans,proof=weekly_engine.answer(active,home,model,persona,org,emp,room,text,history);self.current=(mid,text,ans,proof);return ans,proof
        def message(self,room):
            self.current=None;super().message(room)
            if self.current is None:return
            mid,q,a,proof=self.current;self.current=None
            anchor=self.db.execute('SELECT id FROM anchor WHERE room=?',(room,)).fetchone()
            if not anchor:return
            hits=[r for r in self.rows('messages',room) if r.get('id')==anchor[0] and r.get('quoted_message_id')==mid and r.get('author_id')==self.emp and r.get('body')==a]
            if len(hits)!=1:return
            with self.db:self.db.execute('INSERT INTO weekly_pair VALUES(?,?,?,?,?,?)',(epoch,room,anchor[0],mid,hashbytes(q.encode()),hashbytes(a.encode())))
            # No business values, customer text or credentials in ops logs.
            facts=[]
            for c in proof['calls']:
                reads=[r.get('file') for r in c['audit'] if r.get('type')=='data-read'];need(reads==['sales.csv','refunds.csv'] and re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}',c['id']) and c['view'] in ('total','region'),'AUDIT')
                facts.append(dict(id=c['id'],view=c['view'],result_sha256=hashbytes(canonical(c['result'])),read_files=reads))
            resident.emit('weekly_turn',origin=mid,reply=anchor[0],session=proof['session'],history_pairs=proof['history_pairs'],sdk_exit=proof['sdk_exit'],calls=facts)
    w=Weekly(boot,release,cfg,employee,None);w.engine=w
    w.db.execute('CREATE TABLE IF NOT EXISTS weekly_pair(epoch TEXT,room TEXT,reply TEXT,origin TEXT,qsha TEXT,asha TEXT,PRIMARY KEY(epoch,room,reply))');w.listen()

if __name__=='__main__':
    try:run()
    except Exception as err:
        tag=str(err) if type(err).__name__ in ('ValueError','EngineError','Stop','Gate','WeeklyError') and re.fullmatch('[A-Z][A-Z0-9_]{0,64}',str(err)) else 'WEEKLY_UNAVAILABLE';print(json.dumps(dict(event='stopped',code=tag)),flush=True);sys.exit(2)
