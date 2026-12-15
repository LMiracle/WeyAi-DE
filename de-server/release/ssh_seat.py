"""Pinned Linux OpenSSH adapter. Bootstrap inputs are operator-owned, never HTTP parameters."""
import base64, hashlib, ipaddress, json, os, re, selectors, stat, subprocess, tempfile, time
from dataclasses import dataclass
from pathlib import Path
from cryptography.hazmat.primitives.serialization import load_ssh_public_key
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from ledger import Ledger,Refused,canon,key,need
from catalog import candidate
from control import Control

@dataclass(frozen=True)
class Peer:
    address:str
    port:int
    user:str
    public_key:str
    fingerprint:str
    def __post_init__(self):
        try: address=ipaddress.ip_address(self.address)
        except ValueError:raise Refused('SSH_ADDRESS') from None
        need(str(address)==self.address and '%' not in self.address and not (address.is_unspecified or address.is_multicast),'SSH_ADDRESS')
        need(type(self.port) is int and 1<=self.port<=65535 and type(self.user) is str and re.fullmatch('[a-z][a-z0-9_-]{0,30}',self.user) and self.user!='root','SSH_ACCOUNT')
        need(type(self.public_key) is str and re.fullmatch('ssh-ed25519 [A-Za-z0-9+/]{68}',self.public_key),'SSH_HOST_KEY')
        try: pub=load_ssh_public_key(self.public_key.encode())
        except (ValueError,TypeError):raise Refused('SSH_HOST_KEY') from None
        raw=base64.b64decode(self.public_key.split()[1],validate=True)
        pin='SHA256:'+base64.b64encode(hashlib.sha256(raw).digest()).decode().rstrip('=')
        need(isinstance(pub,Ed25519PublicKey) and pin==self.fingerprint,'SSH_HOST_KEY')
    @property
    def binding(self):return 'ssh-ed25519:'+key([self.address,self.port,self.user,self.fingerprint])

class SshSeat:
    def __init__(self,peer,identity_file,files):
        self.peer,self.files=peer,files
        path=Path(identity_file);need(path.is_absolute() and path.resolve()==path,'SSH_IDENTITY');s=path.stat()
        need(stat.S_ISREG(s.st_mode) and s.st_uid==os.geteuid() and s.st_mode&0o077==0,'SSH_IDENTITY')
        self._identity=path
    def identity(self):return self.peer.binding  # enrolled identity; wire authentication is mandatory on *every* command
    def _request(self,verb,digest,stream=None):
        need(verb in ('probe','upload-runtime','upload-employee','apply','inspect','presence') and re.fullmatch('[0-9a-f]{64}',digest),'ACTION')
        with tempfile.TemporaryDirectory(prefix='de-pin-',dir='/tmp') as td:
            kh=Path(td)/'hosts';kh.write_text('de-pinned '+self.peer.public_key+'\n',encoding='ascii')
            opts=['BatchMode=yes','IdentityAgent=none','IdentitiesOnly=yes','PreferredAuthentications=publickey','CertificateFile=none','PasswordAuthentication=no','KbdInteractiveAuthentication=no','ForwardAgent=no','ForwardX11=no','ClearAllForwardings=yes','ControlMaster=no','ControlPath=none','HostKeyAlias=de-pinned','HostKeyAlgorithms=ssh-ed25519','StrictHostKeyChecking=yes','UpdateHostKeys=no','VerifyHostKeyDNS=no','GlobalKnownHostsFile=/dev/null','UserKnownHostsFile='+str(kh),'ConnectionAttempts=1','ConnectTimeout=8','ServerAliveInterval=8','ServerAliveCountMax=2']
            args=['/usr/bin/ssh','-F','/dev/null','-T',*[v for opt in opts for v in ('-o',opt)],'-i',str(self._identity),'-p',str(self.peer.port),'-l',self.peer.user,'--',self.peer.address,'de-release',verb,digest]
            with subprocess.Popen(args,stdin=subprocess.DEVNULL if stream is None else stream,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,env={'PATH':'/usr/bin:/bin','LANG':'C'}) as p:
                end=time.monotonic()+120;output=bytearray()
                try:
                    with selectors.DefaultSelector() as sel:
                        sel.register(p.stdout,selectors.EVENT_READ)
                        while True:
                            need(sel.select(max(0,end-time.monotonic())) and time.monotonic()<end,'SSH_TIMEOUT');part=os.read(p.stdout.fileno(),4096)
                            if not part:break
                            output.extend(part);need(len(output)<=16384,'SSH_REPLY_SIZE')
                    code=p.wait(timeout=max(0,end-time.monotonic()))
                except subprocess.TimeoutExpired:raise Refused('SSH_TIMEOUT') from None
                finally:
                    if p.poll() is None:p.kill();p.wait()
            if code==255:raise Refused('SSH_CONNECTION_OR_AUTH')
            try: reply=json.loads(output)
            except (ValueError,UnicodeError):raise Refused('SSH_INVALID_REPLY') from None
            need(isinstance(reply,dict),'SSH_INVALID_REPLY')
            if code:
                known={'TARGET','ROOT','BINDING','SOURCE_DRIFT','NOT_INSTALLED','ALREADY_ACTIVE','UPLOAD_SIZE','UPLOAD_DIGEST','INSTALLED_PAYLOAD','RECEIVER_ERROR','RECEIVER_UID','RUNTIME_INSTALL_BINDING','COMPANION_BINDING','ACTION'}
                reason=reply.get('error');raise Refused('TARGET_'+reason if isinstance(reason,str) and reason in known else 'SSH_TARGET_REFUSED')
            return reply
    def install(self,body,digest):
        need(body['binding']==self.identity() and key(body)==digest,'HOST_BINDING')
        probe=self._request('probe',digest)
        need(probe==dict(target=body['target'],runtime_root=body['runtime_root'],employee_root=body['employee_root'],empty=True),'SSH_PREFLIGHT')
        for kind in ('runtime','employee'):
            with getattr(self.files,kind).open('rb') as stream:
                receipt=self._request('upload-'+kind,body[kind+'_sha256'],stream)
                need(receipt==dict(bytes=os.fstat(stream.fileno()).st_size,sha256=body[kind+'_sha256']),'TRANSFER_RECEIPT')
        with tempfile.TemporaryFile(dir='/tmp') as stream:
            stream.write(canon(body).encode());stream.seek(0)
            need(self._request('apply',digest,stream)=={'applied':digest},'APPLY_RECEIPT')
    def inspect_release(self,digest):
        reply=self._request('inspect',digest);return dict(reply,binding=self.identity())
    def presence(self,digest):return self._request('presence',digest)

def ssh_control(db,files,registration,peer,identity_file,computer=None):
    """Compose the existing release API and ledger with a trusted single-employee SSH enrollment."""
    seat=SshSeat(peer,identity_file,files);need(registration['binding']==seat.identity(),'HOST_BINDING')
    source=lambda:candidate(files,registration);body=source();ledger=Ledger(db)
    ledger.enroll(body['target'],body['binding']);ledger.stage(body);return Control(ledger,source,seat,computer)
