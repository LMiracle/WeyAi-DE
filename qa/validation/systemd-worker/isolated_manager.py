"""Test the archived package on a private PID 1; the WSL system manager owns only a temporary resource scope."""
import hashlib,importlib.util,json,os,re,secrets,shutil,socket,sqlite3,stat,struct,subprocess as sp,sys,time
from pathlib import Path as P
H=P(__file__).resolve().parent; R=H.parents[2]; E=R/'qa/evidence'; LAST=E/'verify13-hostpkg-4283cfdc96fe931a'; UNIT='weyai-de-worker.service'; ROOT=P('/tmp/root')
def load(name,script):
    spec=importlib.util.spec_from_file_location(name,script);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
q=load('pkg_fixture',H.parent/'host-package/isolated.py'); event=q.event;cmd=q.cmd; target=q.target;write=q.write

def until(fn,seconds,tag):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        val=fn()
        if val:return val
        time.sleep(.12)
    raise RuntimeError(tag)

def prepare(token):
    q.create_root();write('qa/fixture-id',token);write('etc/machine-id',secrets.token_hex(16)+'\n');cmd('mount','-t','tmpfs','-o','mode=755,nosuid,nodev,size=32M','de-qa-run',target('/run'))
    for n in ('systemd','systemd-executor','systemd-shutdown'):
        q.bind('/usr/lib/systemd/'+n,target('/usr/lib/systemd/'+n))
    # Only guest targets, no host services/generators. Keep the product unit and its dependencies untouched.
    for n in ('qa','sysinit','basic','network','sockets','paths','timers','slices','shutdown'):
        write('etc/systemd/system/'+n+'.target','[Unit]\nDescription=Isolated test '+n+'\nDefaultDependencies=no\n'+('Wants=basic.target\nAfter=basic.target\n' if n=='qa' else ''))
    write('etc/systemd/system.conf','[Manager]\nDefaultStandardOutput=null\nDefaultStandardError=null\nLogLevel=warning\n');write('etc/hostname','A-test-linux\n');q.bind('/dev/null',target('/dev/console'));target('/dev/fd').symlink_to('/proc/self/fd');target('/run/netns').mkdir();p=target('/run/netns/weyai-de');p.touch();cmd('mount','--bind','/proc/self/ns/net',p)
    rec=json.loads((LAST/'receipt.json').read_bytes());z=LAST/rec['archive'];assert rec['status']=='PASS_ISOLATED_DPKG_INSTALL' and q.filehash(z)==rec['sha256']=='b96818d2d4400b87db7c7a9b20bc226a777ab9e3297d05b0c94c95d9f89398bf';shutil.copyfile(z,target('/qa/host.deb'));q.inside('dpkg','-i','/qa/host.deb')
    assert q.filehash(target('/usr/lib/systemd/system/'+UNIT))==rec['source_sha256']['de-client/service/'+UNIT] and q.filehash(target('/opt/weyai-de/service/resident.py'))==rec['source_sha256']['de-client/service/resident.py'];account=json.loads(q.inside('python3','-IB',q.PUB,'check-account'));assert not list(target('/etc/systemd/system').glob(UNIT+'*'))
    old=json.loads((E/'verify13-ssh-release-1b2d216b31233c33/receipt.json').read_bytes());body=json.loads((E/'verify13-server-release-d5260fe4235df04d/review.json').read_bytes())['release'];body['binding']=old['binding'];canon=lambda x:json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode();raw=canon(body);d=hashlib.sha256(raw).hexdigest();assert d==rec['release']==old['facts']['release']
    runtime=E/'verify13-bundle-20261208T145408Z-2b6a14';app=E/'verify13-installed-211004c2b9c85815/layer';trust='/opt/weyai-de/trusted/'
    for k,src,pub in [('runtime',runtime/'artifact/candidate.zip',runtime/'registration/local-test-root.der'),('employee',app/'employee.zip',app/'root.der')]:
        assert q.filehash(src)==body[k+'_sha256'] and q.filehash(pub)==body[k+'_root'];q.bind(src,target('/qa/'+k+'.zip'));write(trust+k+'.der',pub.read_bytes())
    write('/qa/registration.json',canon(body['target']));target(q.SEAT).mkdir(parents=True);py=['python3','-IB'];
    for n in ('install.py','employee_release.py'):write('/qa/'+n,(R/'de-client/distribution'/n).read_bytes())
    q.inside(*py,'/qa/install.py','install','/qa/runtime.zip',trust+'runtime.der','/qa/registration.json',q.SEAT);q.inside(*py,'/qa/employee_release.py','install','/qa/runtime.zip','/qa/employee.zip',trust+'employee.der',q.SEAT);write(q.SEAT+'/release.json',raw);write('/etc/weyai-de/approval.json',canon(dict(release=d,target=body['target'],binding=body['binding'])),0o600);assert json.loads(q.inside(*py,q.PUB,'prepare'))['status']=='PUBLISHED';assert not any(target('/opt/weyai-de/running').iterdir());event('installed',dict(archive=rec['sha256'],release=d,unit=rec['source_sha256']['de-client/service/'+UNIT],account=account));return d,account

def admin_socket(pidfileproc):
    if pidfileproc.poll() is not None:raise RuntimeError('GUEST_EXIT_'+str(pidfileproc.returncode))
    sock=target('/run/systemd/private');
    if not sock.exists():return None
    try:
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(1);s.connect(str(sock));pid,uid,_=struct.unpack('3i',s.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
    except (ConnectionRefusedError,FileNotFoundError):return None
    proc=P('/proc')/str(pid);assert pid>1 and uid==0 and os.path.samefile(proc/'root',ROOT) and os.path.samefile(proc/'exe','/usr/lib/systemd/systemd') and next(x for x in (proc/'status').read_text().splitlines() if x.startswith('NSpid:')).split()[-1]=='1';return pid

def ctl(pid,*args):
    # No host bus fallback: enter the authenticated guest manager's mount/PID namespaces and root.
    env={'PATH':'/usr/sbin:/usr/bin:/bin','LANG':'C','SYSTEMD_IN_CHROOT':'0','SYSTEMD_PAGER':'cat'};r=sp.run(['nsenter','-t',str(pid),'--mount','--pid','--root','--wdns=/','--','/usr/bin/systemctl','--system','--no-ask-password','--no-pager',*args],capture_output=True,env=env,timeout=12);return r.returncode,r.stdout.decode().strip(),r.stderr.decode().strip()

def props(pid):
    rc,s,_=ctl(pid,'show',UNIT,'-p','MainPID','-p','ActiveState','-p','SubState','-p','NRestarts','-p','InvocationID','-p','Result','-p','ExecMainCode','-p','ExecMainStatus','-p','FragmentPath');assert rc==0;return dict(l.split('=',1) for l in s.splitlines())

def presence():
    try:
        with socket.socket(socket.AF_UNIX) as conn:
            conn.settimeout(3);conn.connect(str(target('/run/weyai-de/employee.sock')));raw=conn.recv(4096)
            if not raw:return None
            v=json.loads(raw);return v if v.get('im_online') is True else None
    except (FileNotFoundError,ConnectionRefusedError,TimeoutError):return None

def audit_worker(manager,p,a,computer,d):
    v=props(manager);assert v['ActiveState']=='active' and v['SubState']=='running' and v['FragmentPath']=='/usr/lib/systemd/system/'+UNIT;inner=int(v['MainPID']);assert inner>1
    # Resolve the namespace PID through the guest's private /proc mount; never signal an outer PID.
    proc=P('/proc')/str(manager)/'root/proc'/str(inner);s=(proc/'status').read_text().splitlines();get=lambda k:next(x for x in s if x.startswith(k+':')).split()[1:];assert get('Uid')==[str(a['uid'])]*4 and get('PPid')==['1'] and get('CapEff')==['0000000000000000'];assert (proc/'cmdline').read_bytes().split(b'\0')[:-1]==[b'/usr/bin/python3',b'-I',b'-B',b'/opt/weyai-de/service/resident.py'];mounts=(proc/'mountinfo').read_text().splitlines();assert any(l.split()[4]=='/opt/weyai-de/running' and 'ro' in l.split()[5].split(',') for l in mounts);assert p['release']==d and p['computer']==computer and p['target']['employee']=='A-sales';return dict(properties=v,ready=p,uid=a['uid'],ppid=1,read_only=True)

def main():
    assert os.getpid()==1 and os.geteuid()==0 and __debug__ and len(sys.argv)==6;token=sys.argv[1];assert re.fullmatch('weyai-qa-[0-9a-f]{16}',token);assert all(os.readlink('/proc/self/ns/'+n)!=s for n,s in zip(('mnt','uts','net','pid'),sys.argv[2:]));assert socket.if_nameindex()==[(1,'lo')] and P('/proc/self/cgroup').read_text().strip()=='0::/system.slice/'+token+'.scope'
    cmd('mount','-t','tmpfs','-o','mode=1777,size=1800M,nosuid,nodev','de-qa','/tmp');assert cmd('stat','-f','-c','%T','/tmp')=='tmpfs';socket.sethostname(b'A-test-linux');cmd('ip','link','set','lo','up');d,a=prepare(token);im=launcher=None;pid=None
    try:
        launcher=sp.Popen(['unshare','--mount','--propagation','private','--pid','--fork','--kill-child','--mount-proc','python3','-IB',str(H/'guest.py'),token,*[os.readlink('/proc/self/ns/'+n) for n in ('mnt','pid','cgroup')]],env=q.ENV,stdin=sp.DEVNULL,stdout=sp.DEVNULL);pid=until(lambda:admin_socket(launcher),22,'PRIVATE_PID1_TIMEOUT');rc,_,err=ctl(pid,'start','qa.target');assert rc==0,('QA_TARGET',rc,err);event('private_manager',dict(outer_pid=pid,guest_pid=1,engine='systemd',worker_before=props(pid)))
        rc,_,_=ctl(pid,'start',UNIT);assert rc!=0 and props(pid)['MainPID']=='0' and not target(q.STATE).exists();event('missing_boot_refused',dict(exit=rc))
        imcase=load('im_fixture',H.parent/'resident/scenario.py');im,port,(owner,_,_)=imcase.start_im();api=imcase.call_api;code=api(port,'/api/computers',owner,{},201)['code'];pair=api(port,'/api/computers/pair',payload={'code':code,'hostName':'A-test-linux','engines':['claude']});comp=pair['computerId'];assert pair['companyId']=='A';api(port,'/api/agents/A-sales/computer',owner,{'computerId':comp,'engine':'claude'});f=write(q.BOOT,json.dumps(dict(release=d,computer=comp,device_token=pair['deviceToken'],im_base=f'http://127.0.0.1:{port}',model_base='http://127.0.0.1:9/v1'))+'\n',0o600);before=(f.stat().st_ino,f.stat().st_mtime_ns);assert f.stat().st_uid==0 and stat.S_IMODE(f.stat().st_mode)==0o600
        rc,_,err=ctl(pid,'start',UNIT);assert rc==0,('UNIT_START',rc,err);one=audit_worker(pid,until(presence,24,'FIRST_READY'),a,comp,d);assert one['properties']['NRestarts']=='0';event('first_ready',one)
        rc,_,err=ctl(pid,'kill','--signal=SIGKILL','--kill-whom=main',UNIT);assert rc==0,('KILL',rc,err);mid=until(lambda: (s if (s:=props(pid))['SubState']=='auto-restart' and s['MainPID']=='0' else None),4,'RESTART_PENDING');event('signal_seen',mid)
        two=audit_worker(pid,until(presence,30,'SECOND_READY'),a,comp,d);assert two['properties']['NRestarts']=='1' and all(one['properties'][k]!=two['properties'][k] for k in ('MainPID','InvocationID')) and one['ready']['worker']!=two['ready']['worker'];assert before==(f.stat().st_ino,f.stat().st_mtime_ns);event('automatically_restarted',two)
        with sqlite3.connect(target(q.STATE).as_uri()+'?mode=ro',uri=True) as db:scope=[json.loads(x[0]) for x in db.execute('select value from scope')];assert len(scope)==1 and scope[0][1]==comp
        count=cmd('setpriv','--reuid=postgres','--regid=postgres','--clear-groups','/usr/lib/postgresql/16/bin/psql','-XAtqw','-h','/tmp/im/s','-p','35432','-d','t03_test','-c',"select count(*) from computers where company_id='A' and revoked_at is null and id='"+comp+"';");assert count=='1';rc,_,_=ctl(pid,'stop',UNIT);assert rc==0 and props(pid)['ActiveState']=='inactive' and not target('/run/weyai-de/employee.sock').exists();event('finished',dict(status='PASS_PRIVATE_SYSTEMD_RECOVERY',computer=comp,scope_count=len(scope),im_device_rows=int(count),boot_unchanged=True,real_im=True,provider_called=False,whole_machine_reboot=False))
    finally:
        if sys.exc_info()[0] and pid:
            try:event('failure_unit',props(pid))
            except Exception:pass
        if launcher and launcher.poll() is None:launcher.kill();launcher.wait(timeout=10)
        if im and im.poll() is None:im.terminate();im.wait(timeout=10)
if __name__=='__main__':main()
