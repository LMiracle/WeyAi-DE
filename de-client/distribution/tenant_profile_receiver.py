"""DE-Client data-only profile receiver, called as a non-root Linux seat user over stdin.
A local operator authorizes a specific target + public key + frozen digest before apply.
Nothing from the package is executed. The active pointer is a transactional SQLite row.
"""
from pathlib import Path
from contextlib import closing
import hashlib,json,os,re,sqlite3,stat,sys,tempfile
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.exceptions import InvalidSignature

def need(ok,code):
    if not ok:raise ValueError(code)
def enc(v):return json.dumps(v,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()
def sha(b):return hashlib.sha256(b).hexdigest()
def hex64(s):return type(s) is str and re.fullmatch('[a-f0-9]{64}',s)
def valid_id(s):return type(s) is str and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,79}',s)
def syncdir(p):
    fd=os.open(p,os.O_RDONLY|os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)

def leaves(config):
    p=config['profile'];return {'onboarding-config.json':enc(config),'SOUL.md':p['soul'].encode(),'AGENT.md':p['agent'].encode(),'MEMORY.md':p['memory'].encode(),'rules.md':p['rules'].encode(),'resources.json':enc({k:p[k] for k in ('owner','host','groups','skills','plugins')})}

def verify(body,sig,reg):
    need(set(body)=={'format','target','config','config_sha256'} and body['format']=='de-signed-onboarding/1','FORMAT');cfg=body['config'];t=body['target'];rv=reg['revision'];pin=reg['digest']
    need(t==reg['target'] and cfg['format']=='de-onboarding-config/1' and (cfg['tenant'],cfg['employee'],cfg['workspace'],cfg['profile']['host'])==(t['tenant'],t['employee'],t['workspace'],t['host']),'TARGET_MISMATCH')
    need(type(cfg['revision']) is int and cfg['revision']==rv and body['config_sha256']==pin==sha(enc(cfg)),'NOT_APPROVED');need(type(sig) is str and re.fullmatch('[a-f0-9]{128}',sig),'SIGNATURE')
    try:Ed25519PublicKey.from_public_bytes(bytes.fromhex(reg['public'])).verify(bytes.fromhex(sig),enc(body))
    except InvalidSignature:raise ValueError('SIGNATURE') from None
    return leaves(cfg)

def readback(slot,reg):
    p=slot/reg['digest'];need(p.is_dir() and p.resolve()==p,'TARGET_MISSING')
    def read(n,limit):
        f=p/n;s=f.lstat();need(stat.S_ISREG(s.st_mode) and s.st_uid==os.geteuid() and s.st_nlink==1 and not s.st_mode&0o222 and s.st_size<=limit,'TARGET_DRIFT');return f.read_bytes()
    wire=read('release.json',192000);body=json.loads(wire);sig=read('signature.hex',128).decode('ascii');need(enc(body)==wire,'TARGET_DRIFT');parts=verify(body,sig,reg);need({f.name for f in p.iterdir()}==set(parts)|{'release.json','signature.hex'},'TARGET_DRIFT');result={}
    for n,data in parts.items():
        b=read(n,192000);need(b==data,'TARGET_DRIFT');result[n]=sha(b)
    return dict(target=reg['target'],revision=reg['revision'],config_sha256=reg['digest'],release_sha256=sha(wire),files=result,im_online=None)

def runtime_presence(base,reg):
    import socket,struct
    unknown={'im_online':None};t=reg['target']
    directory=base/'r'/sha(enc([t['tenant'],t['employee']]))[:24];sock=directory/'online.sock'
    try:
        for obj in (directory,sock):
            st=obj.lstat();need(obj.resolve()==obj and st.st_uid==os.geteuid() and not st.st_mode&0o077,'STATUS_PATH')
        need(stat.S_ISSOCK(sock.lstat().st_mode),'STATUS_PATH')
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as s:
            s.settimeout(4);s.connect(str(sock));_,uid,_=struct.unpack('3i',s.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12));need(uid==os.geteuid(),'STATUS_PEER')
            with s.makefile('rb') as f:line=f.readline(2049)
        need(0<len(line)<=2048 and line.endswith(b'\n'),'STATUS_FORMAT');v=json.loads(line);need(set(v)=={'tenant','workspace','employee','revision','digest','room','computer','heartbeat'} and all(v[k]==t[k] for k in ('tenant','workspace','employee')) and v['revision']==reg['revision'] and v['digest']==reg['digest'] and v['heartbeat'] is True and valid_id(v['room']) and valid_id(v['computer']),'STATUS_BINDING');return dict(v,im_online=True)
    except (OSError,ValueError,KeyError,TypeError):return unknown


def send_activation(target,ticket,signature,*,departure=False,pair=False):
    import socket,struct
    directory=Path('/run/weyai-de/pair' if pair else '/run/weyai-de/activate');not_ready='PAIR_BROKER_NOT_READY' if pair else 'STARTER_NOT_READY';sock=directory/(sha(enc([target['tenant'],target['employee']]))+'.sock')
    try:
        for p in (directory,*directory.parents):
            st=p.lstat();need(stat.S_ISDIR(st.st_mode) and p.resolve()==p and st.st_uid==0 and not st.st_mode&0o022,'ACTIVATION_PATH')
        st=sock.lstat();need(stat.S_ISSOCK(st.st_mode) and st.st_uid==os.geteuid() and stat.S_IMODE(st.st_mode)==0o600,'ACTIVATION_PATH')
    except FileNotFoundError:raise ValueError(not_ready) from None
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as s:
        s.settimeout(45 if departure or pair else 8)
        try:s.connect(str(sock))
        except (ConnectionRefusedError,FileNotFoundError):raise ValueError(not_ready) from None
        _,uid,_=struct.unpack('3i',s.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12));need(uid==0,'ACTIVATION_PEER');s.sendall(enc(dict(ticket=ticket,signature=signature))+b'\n');s.shutdown(socket.SHUT_WR)
        with s.makefile('rb') as f:line=f.readline(2049 if departure or pair else 513)
    if pair:
        need(0<len(line)<=2048 and line.endswith(b'\n'),'PAIR_RECONCILE_REQUIRED');ack=json.loads(line)
        fixed=dict(format='de-paired/1',target=target,revision=ticket['revision'],digest=ticket['digest'],owner=ticket['owner'],request_id=ticket['request_id'])
        need(type(ack) is dict and set(ack)==set(fixed)|{'computer','room'} and all(type(ack[k]) is type(v) and ack[k]==v for k,v in fixed.items()) and valid_id(ack['computer']) and valid_id(ack['room']),'PAIR_RECONCILE_REQUIRED')
        return ack
    if departure:
        need(0<len(line)<=2048 and line.endswith(b'\n'),'DEPARTURE_RECEIPT');ack=json.loads(line);need(type(ack) is dict and ack.get('digest')==ticket['digest'] and ack.get('request_id')==ticket['request_id'],'DEPARTURE_RECEIPT');return ack
    need(0<len(line)<=512 and line.endswith(b'\n'),'ACTIVATION_RECONCILE');ack=json.loads(line);need(ack==dict(state='start_requested',digest=ticket['digest']),'ACTIVATION_RECONCILE');return ack


def main(req,base):
    need(sys.platform=='linux' and os.geteuid()!=0,'NONROOT_REQUIRED');op=req['op'];t=req['target'];need(op in ('authorize','apply','inspect','presence','activate','retire','retire_status','pair','pair_status') and type(t) is dict and set(t)=={'tenant','workspace','employee','host','instance'} and all(valid_id(x) for x in t.values()),'TARGET');need(hex64(req['digest']) and type(req['revision']) is int and 0<req['revision']<2**53,'FORMAT')
    if op in ('retire','retire_status'):
        # No open handle into the install slot during cleanup. The pinned root broker
        # independently verifies the action signature and exact enrollment, even after deletion.
        ticket=req.get('ticket');need(set(req)=={'op','target','revision','digest','ticket','signature'} and type(ticket) is dict and ticket.get('format')==('de-retire/1' if op=='retire' else 'de-retire-status/1') and ticket.get('target')==t and ticket.get('revision')==req['revision'] and ticket.get('digest')==req['digest'] and type(req['signature']) is str and re.fullmatch('[a-f0-9]{128}',req['signature']),'DEPARTURE_BINDING')
        return send_activation(t,ticket,req['signature'],departure=True)
    key=sha(enc([t['tenant'],t['employee']]))
    marker=Path('/run/weyai-de/activate')/(key+'-retired')
    def active_seat():
        # The broker publishes this root-managed marker outside the deleted home slot.
        # Permission or other IO errors are not evidence of absence.
        try:marker.lstat()
        except FileNotFoundError:return
        raise ValueError('DEPARTURE_FENCED')
    active_seat()
    def owned(p):
        s=p.lstat();need(stat.S_ISDIR(s.st_mode) and p==p.resolve() and s.st_uid==os.geteuid() and not s.st_mode&0o077,'PRIVATE_DIRECTORY')
    if op=='authorize':base.mkdir(mode=0o700,exist_ok=True)
    owned(base);slot=base/key
    if op=='authorize':slot.mkdir(mode=0o700,exist_ok=True)
    owned(slot);dbpath=slot/'registration.sqlite';need(not dbpath.is_symlink(),'PRIVATE_DIRECTORY');mode='rwc' if op=='authorize' else 'rw'
    with closing(sqlite3.connect(dbpath.as_uri()+'?mode='+mode,uri=True,isolation_level=None,timeout=5)) as db:
        db.execute('BEGIN IMMEDIATE');active_seat()
        if op=='authorize':db.execute('CREATE TABLE IF NOT EXISTS seat(id INTEGER PRIMARY KEY CHECK(id=1), reg TEXT NOT NULL, active TEXT)')
        row=db.execute('SELECT reg,active FROM seat WHERE id=1').fetchone();reg=json.loads(row[0]) if row else None
        if op=='authorize':
            pub=req['public'];need(hex64(pub),'FORMAT');new=dict(target=t,public=pub,digest=req['digest'],revision=req['revision'])
            if reg:
                need(reg==new or (reg['target']==t and reg['public']==pub and new['revision']>reg['revision']),'ENROLLMENT_CONFLICT');db.execute('UPDATE seat SET reg=? WHERE id=1',(enc(new).decode(),))
            else:db.execute('INSERT INTO seat VALUES(1,?,NULL)',(enc(new).decode(),))
            result=dict(authorized=req['digest'],target=t,revision=req['revision'],public=pub)
        else:
            need(reg and t==reg['target'] and req['digest']==reg['digest'] and req['revision']==reg['revision'],'NOT_APPROVED');pin=reg['digest']
            if op in ('pair','pair_status'):
                need(row[1] is None and set(req)=={'op','target','revision','digest','ticket','signature'},'PAIR_BINDING')
                ticket=req['ticket'];sig=req['signature']
                need(type(ticket) is dict and set(ticket)=={'format','target','revision','digest','owner','request_id','expires'} and ticket['format']==('de-pair/1' if op=='pair' else 'de-pair-status/1') and ticket['target']==t and type(ticket['revision']) is int and ticket['revision']==reg['revision'] and ticket['digest']==pin and valid_id(ticket['owner']) and type(ticket['request_id']) is str and re.fullmatch('[a-f0-9]{32}',ticket['request_id']) and type(ticket['expires']) is int and type(sig) is str and re.fullmatch('[a-f0-9]{128}',sig),'PAIR_BINDING')
                try:Ed25519PublicKey.from_public_bytes(bytes.fromhex(reg['public'])).verify(bytes.fromhex(sig),enc(ticket))
                except InvalidSignature:raise ValueError('SIGNATURE') from None
                result=send_activation(t,ticket,sig,pair=True)
            elif op=='activate':
                need(row[1]==pin and set(req)=={'op','target','revision','digest','ticket','signature'},'TARGET_NOT_ACTIVE')
                readback(slot,reg);ticket=req['ticket'];sig=req['signature'];need(type(ticket) is dict and ticket.get('format')=='de-activate/1' and ticket.get('target')==t and ticket.get('revision')==reg['revision'] and ticket.get('digest')==pin and type(sig) is str and re.fullmatch('[a-f0-9]{128}',sig),'ACTIVATION_BINDING')
                try:Ed25519PublicKey.from_public_bytes(bytes.fromhex(reg['public'])).verify(bytes.fromhex(sig),enc(ticket))
                except InvalidSignature:raise ValueError('ACTIVATION_SIGNATURE') from None
                # Serialize the target version check and activation handoff against installation changes.
                result=send_activation(t,ticket,sig)
            elif op=='apply':
                body=req['body'];sig=req['signature'];parts=verify(body,sig,reg)
                if not (slot/pin).exists():
                    with tempfile.TemporaryDirectory(dir=slot) as tmp:
                        stage=Path(tmp)/'profile';stage.mkdir(mode=0o700)
                        for n,data in dict(parts,**{'release.json':enc(body),'signature.hex':sig.encode()}).items():
                            with (stage/n).open('xb') as f:f.write(data);f.flush();os.fchmod(f.fileno(),0o400);os.fsync(f.fileno())
                        syncdir(stage);stage.rename(slot/pin);syncdir(slot)
                result=readback(slot,reg);db.execute('UPDATE seat SET active=? WHERE id=1',(pin,))
            else:
                need(row[1]==pin,'TARGET_NOT_ACTIVE');result=readback(slot,reg)
                if op=='presence':
                    db.commit();return runtime_presence(base,reg)
        db.commit();return result

if __name__=='__main__':
    os.umask(0o077)
    try:
        base=Path.home()/'.weyai-de-profiles' if len(sys.argv)==1 else Path(sys.argv[1]);need(len(sys.argv) in (1,2) and base.is_absolute(),'PRIVATE_DIRECTORY');data=sys.stdin.buffer.read(256001);need(len(data)<=256000,'SIZE');print(json.dumps(main(json.loads(data),base)))
    except Exception as exc:
        why=str(exc);print(json.dumps({'error':why if isinstance(exc,ValueError) and re.fullmatch('[A-Z_]{3,40}',why) else 'TARGET_IO'}));sys.exit(2)
