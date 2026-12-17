"""Single admin. Only local CLI can initialize the password; no HTTP bootstrap."""
import hashlib,hmac,json,os,secrets,sys,time
from pathlib import Path


def derive(password,salt):
    if not isinstance(password,str) or len(password)>256:raise ValueError('LOGIN_FAILED')
    return hashlib.scrypt(password.encode(),salt=salt,n=2**15,r=8,p=3,maxmem=64*1024*1024)


def install(root,password,*,replace=False):
    if not isinstance(password,str) or not 12<=len(password)<=256 or not password.strip():raise ValueError('PASSWORD_LENGTH')
    salt=secrets.token_bytes(16)
    record=json.dumps([salt.hex(),derive(password,salt).hex()])
    path=root/'admin.scrypt'
    target=path.with_suffix('.'+secrets.token_hex(8)) if replace else path
    with target.open('x') as out:
        out.write(record);out.flush();os.fsync(out.fileno())
    if replace:os.replace(target,path)


class Login:
    # Serialized by the console lock. Sessions are process-local, never logged or persisted.
    def __init__(self,root):
        self.root=root
        self.sessions={}
        self.failures=[]

    def verify(self,user,password):
        now=time.monotonic()
        self.failures=[t for t in self.failures if t>now-60]
        if len(self.failures)>=6:raise ValueError('LOGIN_LIMIT')
        self.failures.append(now)
        try:salt,stored=map(bytes.fromhex,json.loads((self.root/'admin.scrypt').read_bytes()))
        except (OSError,ValueError,TypeError):raise ValueError('LOGIN_UNAVAILABLE') from None
        if not hmac.compare_digest(derive(password,salt),stored) or user!='admin':raise ValueError('LOGIN_FAILED')
        self.failures.clear()

    def request(self,op,key,body):
        now=time.monotonic()
        self.sessions={k:v for k,v in self.sessions.items() if v>now}
        if op=='login':
            if set(body)!={'username','password'}:raise ValueError('LOGIN_FAILED')
            self.verify(body['username'],body['password'])
            if len(self.sessions)>=16:self.sessions.pop(next(iter(self.sessions)))
            session=secrets.token_urlsafe(32)
            self.sessions[session]=now+8*3600
            return dict(session=session)
        if key not in self.sessions:raise ValueError('SESSION_EXPIRED')
        if op=='logout':
            del self.sessions[key]
            return dict(ok=True)
        if op=='changePassword':
            if set(body)!={'current','password'}:raise ValueError('INVALID_REQUEST')
            self.verify('admin',body['current'])
            if body['password']==body['current']:raise ValueError('PASSWORD_UNCHANGED')
            install(self.root,body['password'],replace=True)
            self.sessions.clear()
            return dict(ok=True)
        return None


if __name__=='__main__':
    os.umask(0o077)
    install(Path('/data'),sys.stdin.readline().rstrip('\r\n'))
    print('INITIALIZED')
