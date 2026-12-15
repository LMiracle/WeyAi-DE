"""Exercise the actual preparer against temporary input paths and a private Ethernet peer.
No systemd, Cumora or host namespace is used for this narrower network check.
"""
import hashlib, importlib.util, json, os, secrets, socket, ssl, subprocess as sp, sys, time
from pathlib import Path
H=Path(__file__).resolve().parent;ROOT=H.parents[2];prod=ROOT/'de-client/transport/seat-boot/prepare.py'

def run_child(previous):
    assert __debug__ and os.geteuid()==0 and os.getpid()==1 and all(os.readlink('/proc/self/ns/'+k)!=v for k,v in zip(('mnt','uts','net','pid'),previous)) and socket.if_nameindex()==[(1,'lo')]
    def cmd(*a):return sp.check_output(a,timeout=12,stderr=sp.DEVNULL)
    cmd('mount','-t','tmpfs','-o','mode=700,size=8M,nosuid,nodev,noexec','qa-seat-test','/tmp');socket.sethostname(b'A-test-linux')
    s=importlib.util.spec_from_file_location('product',prod);m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
    m.ETC=Path('/tmp/qa-config');m.RELEASE=Path('/tmp/qa-published/release.json');m.NETNS=Path('/tmp/qa-run/netns');m.ETC.mkdir(mode=0o700);m.RELEASE.parent.mkdir();m.NETNS.parent.mkdir();sys.argv=[str(prod)];os.umask(0o077)
    def write(path,obj):path.write_bytes(json.dumps(obj).encode());path.chmod(0o600)
    target={'tenant':'A','employee':'A-sales','im':'sales','instance':'inst-A','host':'A-test-linux'};binding='ssh-ed25519:'+'a'*64
    write(m.RELEASE,{'target':target,'format':'de-release/1','binding':binding});d=m.sha(m.RELEASE.read_bytes());t=secrets.token_urlsafe(32);mac='02:00:00:ab:cd:01'
    n={'release':d,'parent':'deuplink0','parent_mac':mac,'source':'203.0.113.1','endpoint':'203.0.113.2'}
    e={'release':d,'computer':'comp-1','device_token':t,'im_base':'http://127.0.0.1:18443','model_base':'http://127.0.0.1:9/v1'}
    b=dict(release=d,org='A',employee='A-sales',im='sales',computer=e['computer'],host='im.test.invalid',port=443,ip=n['endpoint'],cert_sha256='b'*64,device_sha256=m.sha(t.encode()))
    write(m.ETC/'approval.json',dict(target=target,binding=binding,release=d));cfg=m.ETC/'seat-network.json';write(cfg,n);write(m.ETC/'im-link.json',b);boot=m.ETC/'employee.boot.jsonl';write(boot,e)
    peer=sp.Popen(['unshare','--net','/usr/bin/sleep','80'],stdin=sp.DEVNULL);server=None;errors={}
    try:
        for _ in range(100):
            if os.stat(f'/proc/{peer.pid}/ns/net').st_ino!=os.stat('/proc/self/ns/net').st_ino:break
            time.sleep(.01)
        else:raise RuntimeError('PEER_NAMESPACE')
        peer_ns=['nsenter','-t',str(peer.pid),'--net','--'];cmd('ip','link','add','deuplink0','address',mac,'type','veth','peer','name','qa-im','netns',str(peer.pid));cmd('ip','link','set','deuplink0','up');cmd(*peer_ns,'ip','link','set','qa-im','up');cmd(*peer_ns,'ip','addr','add',n['endpoint']+'/32','dev','qa-im');cmd(*peer_ns,'ip','route','add',n['source']+'/32','dev','qa-im')
        def rejected(case,kind,expected):
            try:m.main()
            except kind as ex:
                if expected:assert str(ex)==expected
                errors[case]=expected or type(ex).__name__
            else:raise AssertionError('accepted '+case)
            assert not any(os.path.lexists(m.NETNS/k) for k in (m.WORKER,m.EGRESS))
        rejected('missing_ca',FileNotFoundError,None)
        cmd('openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=QA','-addext','basicConstraints=critical,CA:TRUE','-keyout','/tmp/ca.key','-out',str(m.ETC/'im-link-ca.pem'))
        write(cfg,dict(n,parent_mac='02:00:00:ab:cd:02'));rejected('wrong_uplink',m.Refused,'PARENT_MISMATCH');write(cfg,n)
        boot.chmod(0o644);rejected('readable_device_file',m.Refused,'UNTRUSTED_FILE');boot.chmod(0o600)
        m.NETNS.mkdir(mode=0o755);stale=m.NETNS/m.WORKER;stale.write_bytes(b'pre-existing');ino=stale.stat().st_ino
        try:m.main()
        except m.Refused as ex:assert str(ex)=='STALE_HANDLE';errors['existing_handle']=str(ex)
        else:raise AssertionError('stale handle accepted')
        assert stale.stat().st_ino==ino and stale.read_bytes()==b'pre-existing' and not (m.NETNS/m.EGRESS).exists();stale.unlink()
        m.main();assert os.statvfs(m.NETNS).f_fsid==os.statvfs('/tmp').f_fsid
        wn=['nsenter','--net='+str(m.NETNS/m.WORKER),'--'];en=['nsenter','--net='+str(m.NETNS/m.EGRESS),'--']
        wlinks=[r['ifname'] for r in json.loads(cmd(*wn,'ip','-j','link'))];eroutes=json.loads(cmd(*en,'ip','-j','-4','route','show','table','main'));ns=[os.stat(m.NETNS/k).st_ino for k in (m.WORKER,m.EGRESS)];assert wlinks==['lo'] and len(set(ns+[os.stat('/proc/self/ns/net').st_ino]))==3 and len(eroutes)==1 and eroutes[0]['dst']==n['endpoint']
        py="import socket;s=socket.socket();s.settimeout(5);s.bind(('203.0.113.2',0));s.listen(1);print(s.getsockname()[1],flush=True);c,a=s.accept();c.settimeout(3);assert c.recv(1)==b'q';c.sendall(b'r');print(a[0],flush=True)";server=sp.Popen([*peer_ns,sys.executable,'-IB','-c',py],stdout=sp.PIPE);port=int(server.stdout.readline());cmd(*en,sys.executable,'-IB','-c',"import socket;s=socket.create_connection(('203.0.113.2',"+str(port)+"),4);s.sendall(b'q');assert s.recv(1)==b'r'");source=server.communicate(timeout=7)[0].decode().strip();assert server.returncode==0 and source==n['source'];assert not json.loads(cmd('ip','-j','-4','route','show','table','main'))
        return dict(status='PASS_ISOLATED_SEAT_PREPARER',refused=errors,worker_interfaces=wlinks,egress_routes=eroutes,observed_source=source,private_netns_verified=os.readlink('/proc/self/ns/net')!=previous[2],scope='private Linux namespaces; synthetic configuration, not a system boot or Cumora',sha256=hashlib.sha256(prod.read_bytes()).hexdigest())
    finally:
        for p in (server,peer):
            if p and p.poll() is None:p.terminate();p.wait(6)

if __name__=='__main__':
    if len(sys.argv)==1:
        raise SystemExit(sp.run(['unshare','--mount','--propagation','private','--uts','--net','--pid','--fork','--kill-child','--mount-proc',sys.executable,'-IB',__file__,*[os.readlink('/proc/self/ns/'+k) for k in ('mnt','uts','net','pid')]],env={'PATH':'/usr/sbin:/usr/bin:/bin','LANG':'C.UTF-8'},timeout=80).returncode)
    saved=sys.argv[1:];print(json.dumps(run_child(saved)))
