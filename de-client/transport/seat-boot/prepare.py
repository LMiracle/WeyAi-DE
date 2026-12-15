"""Prepare two new network namespaces for one approved pilot seat (Ubuntu 24.04).

No installer, host route, IP forwarding, default gateway, SSH, external API,
existing-interface move or stale namespace adoption. Only the new MACVLAN
child is configured. Consumers are ordered after successful completion.
"""
from contextlib import contextmanager
import fcntl
import hashlib
import hmac
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import ssl
import stat
import subprocess
import sys
import time

ETC = Path('/etc/weyai-de'); RELEASE = Path('/var/lib/weyai-de-host/current/release.json')
NETNS = Path('/run/netns'); WORKER = 'weyai-de'; EGRESS = 'weyai-de-im-egress'; CHILD = 'deim0'
IP = '/usr/sbin/ip'; NSENTER = '/usr/bin/nsenter'
ENV = {'PATH':'/usr/sbin:/usr/bin:/bin','LC_ALL':'C'}

class Refused(Exception):
    """Only static error labels are suitable for the journal."""

def need(ok, tag):
    if not ok: raise Refused(tag)

def sha(raw): return hashlib.sha256(raw).hexdigest()

def unique(pairs):
    obj = {}
    for k,v in pairs:
        need(k not in obj, 'DUPLICATE_FIELD');obj[k]=v
    return obj

def decode(raw):return json.loads(raw, object_pairs_hook=unique)

def protected_dir(path):
    for p in (*reversed(path.parents),path):
        st=p.lstat();need(stat.S_ISDIR(st.st_mode) and st.st_uid==0 and not st.st_mode & 0o022,'UNTRUSTED_DIRECTORY')

def read_fixed(p,private=True):
    protected_dir(p.parent)
    # All ancestors are root-owned and not writable by clients. Reject symlinks,
    # special files and unsafe modes before opening any bytes as the privileged reader.
    st=p.lstat();need(stat.S_ISREG(st.st_mode) and st.st_nlink==1 and st.st_uid==0 and not st.st_mode & (0o077 if private else 0o022) and 0<st.st_size<=65536,'UNTRUSTED_FILE')
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as f:
        need(os.path.samestat(st,os.fstat(f.fileno())),'FILE_CHANGED');data=f.read(65537);need(len(data)==st.st_size,'FILE_CHANGED');return data

def unicast(s):
    try:v=ipaddress.IPv4Address(s)
    except (ValueError,TypeError):raise Refused('IP_ADDRESS') from None
    need(str(v)==s and not (v.is_reserved or v.is_loopback or v.is_multicast or v.is_link_local or v.packed[0]==0),'IP_ADDRESS');return v

def validate(n,b,e,a,raw,hostname):
    r=decode(raw);t=r['target'];digest=sha(raw)
    need(type(n) is dict and set(n)=={'release','parent','parent_mac','source','endpoint'},'NETWORK_FIELDS')
    need(set(b)==set('release org employee im computer device_sha256 host ip port cert_sha256'.split()) and set(e)=={'release','computer','device_token','im_base','model_base'},'BINDING_FIELDS')
    need(set(a)=={'release','binding','target'} and r['format']=='de-release/1' and a['binding']==r['binding'] and a['target']==t and t['host']==hostname and a['release']==b['release']==e['release']==n['release']==digest,'RELEASE')
    need((t['tenant'],t['employee'],t['im'])==(b['org'],b['employee'],b['im']) and e['computer']==b['computer'] and re.fullmatch('[A-Za-z0-9][A-Za-z0-9_-]{0,127}',b['computer']),'DEVICE_BINDING')
    need(re.fullmatch('[A-Za-z0-9_-]{32,256}',e['device_token']) and re.fullmatch('[0-9a-f]{64}',b['device_sha256']) and hmac.compare_digest(sha(e['device_token'].encode()),b['device_sha256']),'DEVICE_CREDENTIAL')
    model=re.fullmatch(r'http://127\.0\.0\.1:([1-9][0-9]{0,4})/v1',e['model_base']);need(e['im_base']=='http://127.0.0.1:18443' and model and 0<int(model[1])<=65535 and int(model[1])!=18443,'LOOPBACK_ONLY')
    need(re.fullmatch(r'deuplink[0-9]{1,2}',n['parent']) and re.fullmatch(r'(?:[0-9a-f]{2}:){5}[0-9a-f]{2}',n['parent_mac']) and n['parent_mac']!='00:00:00:00:00:00' and int(n['parent_mac'][:2],16)%2==0,'PARENT_ID')
    need(n['endpoint']==b['ip'] and unicast(n['source'])!=unicast(n['endpoint']),'ENDPOINT')
    need(type(b['port']) is int and 0<b['port']<=65535 and re.fullmatch('[0-9a-f]{64}',b['cert_sha256']) and len(b['host'])<=253 and '.' in b['host'] and not b['host'].replace('.','').isdigit() and all(re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?',v) for v in b['host'].split('.')),'TLS_BINDING')

def command(args,tag):
    p=subprocess.run(args,env=ENV,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=6)
    need(p.returncode==0,tag);return p.stdout

def ip(prefix,*args):return command([*prefix,IP,*args],'NETWORK_COMMAND')
def rows(prefix,*args):return decode(ip(prefix,'-j',*args))

def parent(n,wait=0):
    name=n['parent'];deadline=time.monotonic()+wait
    while True:
        try: socket.if_nametoindex(name)
        except OSError: links=[]
        else: links=rows([], 'link','show','dev',name)
        if links:
            need(len(links)==1 and links[0]['ifname']==name and links[0].get('link_type')=='ether' and links[0]['address']==n['parent_mac'] and 'master' not in links[0],'PARENT_MISMATCH')
            if {'UP','LOWER_UP'}<=set(links[0]['flags']):break
        need(time.monotonic()<deadline,'PARENT_NOT_READY');time.sleep(.25)
    addrs=rows([], 'addr','show','dev',name)
    need(len(addrs)==1 and all(a['family']=='inet6' and a['scope']=='link' for a in addrs[0]['addr_info']),'PARENT_NOT_DEDICATED')
    for fam in ('-4','-6'):
        need(not any(r.get('dst')=='default' for r in rows([],fam,'route','show','table','all','dev',name)),'PARENT_DEFAULT_ROUTE')
    return links[0]['ifindex']

@contextmanager
def empty_namespace():
    local,peer=socket.socketpair();pid=os.fork()
    if pid==0:
        try:
            local.close();os.unshare(os.CLONE_NEWNET);peer.sendall(b'R');peer.settimeout(75);peer.recv(1)
        except BaseException:os._exit(1)
        os._exit(0)
    peer.close()
    try:
        local.settimeout(5);need(local.recv(1)==b'R','NAMESPACE_CREATE');yield pid
    finally:
        local.close();os.waitpid(pid,0)

def configure(n,computer,wp,ep):
    path=lambda p:f'/proc/{p}/ns/net'
    w=[NSENTER,'--net='+path(wp),'--'];eg=[NSENTER,'--net='+path(ep),'--']
    for prefix in (w,eg):
        need([r['ifname'] for r in rows(prefix,'link','show')]==['lo'],'NOT_EMPTY');ip(prefix,'link','set','dev','lo','up')
    idx=parent(n)
    # Stable, locally administered unicast address prevents stale peer ARP on reboot.
    mac='02:'+':'.join(f'{x:02x}' for x in hashlib.sha256((n['parent_mac']+'|'+computer+'|'+n['source']).encode()).digest()[:5])
    ip([],'link','add','link',n['parent'],'name',CHILD,'netns',str(ep),'address',mac,'type','macvlan','mode','private')
    child=rows(eg,'-d','link','show','dev',CHILD)[0];need(child['link_index']==idx and child['address']==mac and child['linkinfo']['info_kind']=='macvlan' and parent(n)==idx,'CHILD_LINK')
    ip(eg,'link','set','dev',CHILD,'addrgenmode','none');ip(eg,'addr','add',n['source']+'/32','dev',CHILD);ip(eg,'link','set','dev',CHILD,'up')
    ip(eg,'route','add',n['endpoint']+'/32','dev',CHILD,'scope','link','src',n['source'])
    route=rows(eg,'-4','route','show','table','main');need(len(route)==1 and route[0]['dev']==CHILD and route[0]['dst'] in (n['endpoint'],n['endpoint']+'/32') and route[0].get('prefsrc')==n['source'],'ENDPOINT_ROUTE')
    for prefix in (w,eg):
        for fam in ('-4','-6'):need(not rows(prefix,fam,'route','show','default'),'DEFAULT_ROUTE')
    need([r['ifname'] for r in rows(w,'link','show')]==['lo'],'WORKER_NOT_ISOLATED')

def publish(wp,ep):
    # Reserve fixed names exclusively. Never replace, unmount or adopt someone else's handle.
    made=[];mounted=[]
    try:
        for name in (WORKER,EGRESS):
            p=NETNS/name;fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600);os.close(fd);made.append(p)
        for pid,p in zip((wp,ep),made):
            src=f'/proc/{pid}/ns/net';command(['/usr/bin/mount','--bind',src,str(p)],'PUBLISH');mounted.append(p);need(os.path.samefile(src,p),'HANDLE_MISMATCH')
    except BaseException:
        for p in reversed(mounted):command(['/usr/bin/umount',str(p)],'CLEANUP')
        for p in made:p.unlink()
        raise

def main():
    need(os.geteuid()==0 and len(sys.argv)==1,'INVOCATION')
    n,b,e,a=[decode(read_fixed(ETC/k)) for k in ('seat-network.json','im-link.json','employee.boot.jsonl','approval.json')]
    validate(n,b,e,a,read_fixed(RELEASE,False),socket.gethostname());ca=read_fixed(ETC/'im-link-ca.pem',False);ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT);ctx.load_verify_locations(cadata=ca.decode('ascii'));need(ctx.cert_store_stats()['x509_ca']>0,'NO_TRUSTED_CA')
    parent(n,wait=12);protected_dir(NETNS.parent);NETNS.mkdir(mode=0o755,exist_ok=True);protected_dir(NETNS)
    # Serialize this seat's preparers without creating a lock file or touching another seat.
    fd=os.open(NETNS,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB);need(not any(os.path.lexists(NETNS/p) for p in (WORKER,EGRESS)),'STALE_HANDLE')
        with empty_namespace() as wp,empty_namespace() as ep:
            configure(n,b['computer'],wp,ep);publish(wp,ep)
    finally:os.close(fd)

if __name__=='__main__':
    try:main()
    except Refused as ex:sys.exit('SEAT_BOOT_REFUSED: '+str(ex))
    except (OSError,ValueError,TypeError,KeyError,IndexError,RecursionError,subprocess.SubprocessError):sys.exit('SEAT_BOOT_REFUSED: INPUT_OR_OS')
