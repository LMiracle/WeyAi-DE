"""Admission and pre-HTTP TLS checks against owned peers, not a Cumora test.
Run with python -IB on WSL Linux: unshare in a child before making any change.
"""
import hashlib, http.client, json, os, secrets, socket, ssl, subprocess as sp, sys, tempfile, threading
from pathlib import Path

H = Path(__file__).resolve(); R = H.parents[3]; LINK = R / 'de-client/transport/im-link'; sys.path.insert(0, str(LINK))
from im_link import device_digest, serve


def cmd(*args, **kw):
    return sp.run(args, check=True, stdout=sp.PIPE, stderr=sp.PIPE, timeout=12, **kw).stdout


def run_child(net, mount):
    assert __debug__ and os.geteuid() == 0 and os.readlink('/proc/self/ns/net') != net and os.readlink('/proc/self/ns/mnt') != mount
    assert [n for _, n in socket.if_nameindex()] == ['lo']
    cmd('mount', '-t', 'tmpfs', '-o', 'mode=700,nosuid,nodev,noexec,size=12M', 'im-link-test', '/tmp')
    cmd('ip','link','set','lo','up'); cmd('ip','addr','add','192.0.2.2/32','dev','lo')
    os.umask(0o077)
    with tempfile.TemporaryDirectory(dir='/tmp') as temp:
        w = Path(temp)
        def openssl(*args): return cmd('openssl', *args, cwd=w)
        for name in ('anchor','other'):
            openssl('req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN='+name,'-keyout',name+'.key','-out',name+'.crt','-addext','basicConstraints=critical,CA:TRUE','-addext','keyUsage=critical,keyCertSign,cRLSign')
        pins = {}
        for num, name in enumerate(('good','rotated','wrongca','wronghost'), start=1):
            authority = 'other' if name == 'wrongca' else 'anchor'; dns = 'other.test.invalid' if name == 'wronghost' else 'im.test.invalid'
            openssl('req','-new','-newkey','rsa:2048','-nodes','-subj','/CN='+dns,'-addext','subjectAltName=DNS:'+dns,'-addext','basicConstraints=critical,CA:FALSE','-addext','extendedKeyUsage=serverAuth','-keyout',name+'.key','-out',name+'.csr')
            openssl('x509','-req','-in',name+'.csr','-CA',authority+'.crt','-CAkey',authority+'.key','-set_serial',str(num),'-days','1','-copy_extensions','copy','-out',name+'.crt')
            pins[name] = hashlib.sha256(openssl('x509','-in',name+'.crt','-outform','DER')).hexdigest()
        dev = secrets.token_urlsafe(32); release = json.dumps({'target':{'tenant':'A','employee':'A-sales','im':'im-A'}}).encode(); out = []
        for name in pins:
            # Each peer accepts exactly one connection. It counts decrypted application
            # bytes itself, including those too short to parse as an HTTP request.
            with socket.socket() as peer:
                peer.bind(('192.0.2.2',0));peer.listen(1);peer.settimeout(7)
                received = []; peer_errors = []
                def observe():
                    try:
                        srv_ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);srv_ctx.load_cert_chain(w/(name+'.crt'),w/(name+'.key'))
                        with peer.accept()[0] as raw:
                            raw.settimeout(5)
                            try:
                                with srv_ctx.wrap_socket(raw,server_side=True) as tls:
                                    data=b''
                                    while b'\r\n\r\n' not in data and len(data)<8192:
                                        block=tls.recv(1024)
                                        if not block:break
                                        data+=block
                                    received.append(len(data))
                                    if data:
                                        assert name=='good' and ('Authorization: Bearer '+dev).encode() in data and b'GET /api/computers/me/agents HTTP/1.1' in data
                                        reply=b'[{"id":"A-sales","non_public_detail":"withhold"}]';tls.sendall(b'HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Type: application/json\r\nContent-Length: '+str(len(reply)).encode()+b'\r\n\r\n'+reply)
                            except ssl.SSLError:
                                assert name in ('wrongca','wronghost');received.append(0)
                    except Exception as e:peer_errors.append(type(e).__name__)
                obs=threading.Thread(target=observe)
                cfg=dict(release=hashlib.sha256(release).hexdigest(),org='A',employee='A-sales',im='im-A',computer='comp-1',device_sha256=device_digest(dev),host='im.test.invalid',ip='192.0.2.2',port=peer.getsockname()[1],cert_sha256=pins['good' if name=='rotated' else name])
                # Public serve() is exercised by the namespace/Cumora fixture. Here
                # use its TLS construction through the same public function, with
                # a bounded child process so teardown never leaks a serving thread.
                import multiprocessing
                with socket.socket() as local:
                    local.bind(('127.0.0.1',0));local.listen(4);proc=multiprocessing.get_context('fork').Process(target=serve,args=(local,cfg,release,str(w/'anchor.crt')));proc.start();obs.start()
                    try:
                        def get(org,t):
                            c=http.client.HTTPConnection('127.0.0.1',local.getsockname()[1],timeout=8)
                            try:
                                c.request('GET','/api/computers/me/agents',headers={'x-company-id':org,'Authorization':'Bearer '+t});r=c.getresponse();return r.status,json.loads(r.read())
                            finally:c.close()
                        assert get('B',dev)[0]==403 and get('A',secrets.token_urlsafe(32))[0]==403
                        status,value=get('A',dev);assert status==(200 if name=='good' else 502)
                        if name=='good':assert value==[{'id':'A-sales'}]
                        obs.join(8);assert not obs.is_alive() and not peer_errors and len(received)==1 and ((received[0]>0) if name=='good' else (received==[0])),(name,received,peer_errors)
                        out.append(dict(peer=name,status=status,decrypted_http_bytes=received[0]))
                    finally:
                        proc.terminate();proc.join(5);assert not proc.is_alive()
    return dict(status='PASS_TLS_ADMISSION',source_sha256=hashlib.sha256((LINK/'im_link.py').read_bytes()).hexdigest(),peers=out,application='owned TLS peer, not Cumora')


if __name__=='__main__':
    if len(sys.argv)==1:
        assert __debug__ and sys.platform=='linux'
        p=sp.run(['unshare','--net','--mount','--propagation','private','--pid','--fork','--kill-child','--mount-proc',sys.executable,'-IB',str(H),os.readlink('/proc/self/ns/net'),os.readlink('/proc/self/ns/mnt')],env={'PATH':'/usr/sbin:/usr/bin:/bin','LANG':'C.UTF-8'},timeout=70)
        sys.exit(p.returncode)
    assert len(sys.argv)==3;print(json.dumps(run_child(*sys.argv[1:])))
