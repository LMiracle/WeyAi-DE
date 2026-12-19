"""Issue signed, public endpoint profiles. Credentials and origin selection stay operator-side."""
import json,os,re,stat,subprocess,time
from pathlib import Path

SIGNER='''const fs=require('node:fs'),crypto=require('node:crypto');
const key=crypto.createPrivateKey(fs.readFileSync(process.argv[1]));
if(key.asymmetricKeyType!=='ed25519')process.exit(2);
const body=fs.readFileSync(0),v=JSON.parse(body);
const u=new URL(v.origin);
if(u.protocol!=='https:'||u.origin!==v.origin||/(^|[.])cumora[.]ai$/.test(u.hostname)||u.port==='0'||
 !u.hostname.split('.').every(x=>/^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(x)))process.exit(3);
process.stdout.write(crypto.sign(null,body,key).toString('base64'))'''

def origin_for(tenant):
    if not re.fullmatch('[A-Za-z0-9_-]{1,80}',tenant):return None
    directory=Path(os.getenv('DE_PROFILE_ORIGINS',''))
    if not directory.is_absolute() or directory.is_symlink():return None
    path=directory/(tenant+'.origin')
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size>512:return None
        origin=path.read_text(encoding='ascii').removesuffix('\n')
    except (OSError,UnicodeError):return None
    if not re.fullmatch(r'https://[a-z0-9.-]+(?::[1-9][0-9]{0,4})?',origin):return None
    return origin


def issue(org,token,body):
    if set(body)!={'tenantId'}:raise ValueError('INVALID_REQUEST')
    tenant=org.scoped_operator(token,body)['tenant']
    with org._tx() as db:
        row=db.execute('SELECT name FROM tenants WHERE enabled=1 AND org=?',(tenant,)).fetchone()
        if not row:raise ValueError('NOT_FOUND')
        name=row['name']
    origin=origin_for(tenant)
    if not origin or not name.isprintable() or name.strip()!=name or not 0<len(name.encode('utf-16-le'))<=160:raise ValueError('PROFILE_ORIGIN')
    key=Path(os.getenv('DE_PROFILE_SIGNER',''))
    message=json.dumps(dict(version=1,name=name,origin=origin,expires=int(time.time()*1000)+30*86400000),ensure_ascii=False,separators=(',',':'))
    try:
        mode=key.lstat()
        if not key.is_absolute() or not stat.S_ISREG(mode.st_mode) or mode.st_size>8192 or mode.st_nlink!=1 or (os.name=='posix' and mode.st_mode&0o077):raise ValueError('PROFILE_KEY')
        r=subprocess.run(['node','-e',SIGNER,str(key)],input=message.encode(),capture_output=True,timeout=5)
        if r.returncode==3:raise ValueError('PROFILE_ORIGIN')
        if r.returncode or not re.fullmatch(rb'[A-Za-z0-9+/]{86}==',r.stdout):raise ValueError('PROFILE_KEY')
        return dict(body=message,signature=r.stdout.decode('ascii'))
    except (OSError,subprocess.SubprocessError):raise ValueError('PROFILE_KEY') from None
