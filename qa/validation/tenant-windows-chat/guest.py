"""Private WSL stage: activate the very same install, click through, reconcile."""
from contextlib import closing, contextmanager
from threading import Event, Thread
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import subprocess as sp
import sys
from tempfile import TemporaryDirectory
import traceback
from types import SimpleNamespace

HERE=Path(__file__).resolve().parent
QA, ROOT=HERE.parent,HERE.parents[2]
sys.path[:0]=[str(QA/'tenant-departure'),str(ROOT/'de-server/tenant'),str(ROOT/'de-client/service')]
import fixture as f
from employees import Employees
from tenant_delivery import Delivery
from runtime_gate import RuntimeGate

rt,need=f.rt,f.need
ADMIN,OWNER,EMPLOYEE,WORKSPACE,HOST='qa-chat-admin','A-backup','A-sales','A','A-test-linux'
UID=65534
DIAG=False
f.ADMIN=ADMIN


def mount(*args):
    sp.run(['/usr/bin/mount',*map(str,args)],check=True,timeout=8,stderr=sp.DEVNULL)


def materialize(jail, actual, handoff, *, service_bytes=None, employee=EMPLOYEE):
    for rel in ('usr','usr-fixture/lib/weyai-de/tenant-service','dev','proc','tmp','.oldroot',
                'seats','run/weyai-de/activate','etc/weyai-de/tenant-runtime'):
        p=jail/rel
        p.mkdir(parents=True,exist_ok=True)
        while p!=jail:
            p.chmod(0o755)
            p=p.parent
    (jail/'tmp').chmod(0o1777)
    (jail/'etc/weyai-de/tenant-runtime').chmod(0o700)
    for n in ('bin','sbin','lib','lib64'):
        (jail/n).symlink_to('usr/'+n)
    svc=jail/'usr-fixture/lib/weyai-de/tenant-service'
    for name,source in (rt.SVC_SOURCES | {n:f.SERVICE/n for n in ('tenant_activation.py','tenant_launch.py','tenant_retire.py','tenant_im_departure.py')}).items():
        f.private_file(svc/name,source.read_bytes() if service_bytes is None else service_bytes[name],0o444)
    rt.materialize_runtime(jail/'opt/weyai-de/tenant-runtime/active')
    if DIAG=='diagnose-turn':
        # Add only an opt-in observer to the private Python site path. It never
        # records locals, exception messages, requests or credentials.
        lib=jail/'usr-fixture/lib/python3.12'
        lib.mkdir(mode=0o755)
        lib.chmod(0o755)
        f.private_file(lib/'sitecustomize.py', (HERE/'worker_observer.py').read_bytes(),0o444)
    for rel in ('opt','opt/weyai-de','opt/weyai-de/tenant-runtime'):
        (jail/rel).chmod(0o755)
    need(handoff['approval']['target']['employee']==employee,'SEAT_EMPLOYEE')
    seat=f.Seat(jail,employee,OWNER,UID)
    # RuntimeGate compares the registered transport user. In this private passwd
    # view the same Windows-selected non-login account resolves to this seat only.
    seat.user='nobody'
    seat.base.mkdir(mode=0o700)
    mount('--bind',actual,seat.base)
    seat.digest=handoff['approval']['authorized']
    seat.approval=handoff['approval']
    seat.installed=handoff['installed']
    private_home='/'+seat.home.relative_to(jail).as_posix()
    write=f'root:x:0:0:root:/:/bin/false\n{seat.user}:x:{UID}:{rt.GID}:QA:{private_home}:/bin/false\n'
    f.private_file(jail/'etc/passwd',write.encode(),0o444)
    config=seat.slot/seat.digest/'onboarding-config.json'
    observed={k:f.identity(p) for k,p in [('base',seat.base),('slot',seat.slot),('config',config)]}
    need(observed==handoff['inodes'] and rt.w.file_sha(config)==seat.digest,'ORIGINAL_WSL_INSTALL_INODE')
    rt.emit('observation',{'launcher_input':dict(origin='Windows WslTarget, original inodes',inodes=observed,target=seat.approval['target'],digest=seat.digest)})
    r=seat.base/'r'
    # Use a relative path from a privileged-pinned cwd: the non-root identity
    # cannot traverse the parent tmpfs scratch outside the broker root.
    sp.run(['/usr/bin/setpriv',f'--reuid={UID}',f'--regid={rt.GID}','--clear-groups','--no-new-privs','--','/bin/mkdir','-m','700','--','r'],
           cwd=seat.base,env=rt.w.ENV,check=True,timeout=10,stderr=sp.DEVNULL)
    # The pinned SDK writes transient session data in this private workspace.
    # Keep the measured ENOSPC case reproducible; normal acceptance has a
    # bounded quota and otherwise identical launcher, credentials and checks.
    quota='16m' if DIAG=='diagnose-turn' else '128m'
    mount('-t','tmpfs','-o',f'noswap,nodev,nosuid,size={quota},mode=0700,uid={UID},gid={rt.GID}','tmpfs',r)
    st=os.statvfs(r)
    rt.emit('observation',{'workspace_quota_bytes':st.f_blocks*st.f_frsize})
    return seat, json.loads(config.read_bytes())['profile']


@contextmanager
def native_company():
    g=rt.g_im
    overlay,agents=g._host_overlay,g.AGENTS
    def observe(source):
        source=overlay(source)
        needle="app.use('/api',api); app.use('/runtime',runtimeRouter)"
        need(source.count(needle)==1,'NATIVE_OBSERVER_TEMPLATE')
        return source.replace('import {readFileSync,writeSync}','import {appendFileSync,readFileSync,writeSync}').replace(needle,r'''
          app.use((req,res,next)=>{
            if(req.method==='POST' && req.path==='/api/computers/heartbeat'){
              res.once('finish',()=>{if(res.statusCode===200) appendFileSync('../home/tenant-heartbeats','ok\n',{mode:0o600})})
            }
            next()
          }); '''+needle)
    g.AGENTS=(EMPLOYEE,)
    g._host_overlay=observe
    try:
        with g.company() as im:
            yield im
    finally:
        g._host_overlay,g.AGENTS=overlay,agents


def browser(root, port, grant, seat, im, *, pair_onboard=False, actor=ADMIN):
    template=(QA/'a02-web/im_start.sh').read_text()
    source='install -m644 "$here/im_ui_test.py" "$root/im_ui_test.py"'
    need(template.count(source)==1,'BROWSER_TEMPLATE')
    with TemporaryDirectory(dir=root,prefix='chat-browser-') as temp:
        script=Path(temp)/'browser.sh'
        private=Path(temp)/'root'
        private.mkdir()
        script.write_text(template.replace(source,f'install -m644 "{HERE/"cumora_ui.py"}" "$root/im_ui_test.py"'))
        frame=dict(pair_onboard=pair_onboard,actor=actor,console=port,im=im.port,grant=grant,org=f.ORG,employee=EMPLOYEE,owner=OWNER,workspace=WORKSPACE,
                   digest=seat.digest,computer=seat.computer,room=seat.room,question=rt.QUESTION,answer=rt.ANSWER,
                   member=im._tokens[OWNER],assets=im._helper._assets(),diagnose_start=DIAG=='diagnose-start')
        p=sp.run(['/usr/bin/unshare','--mount','--propagation','private','--pid','--fork','--kill-child',
                  '/bin/bash',str(script),'browser',str(private)],input=rt.encode(frame),stdout=sp.PIPE,stderr=sp.DEVNULL,
                 timeout=160,env=rt.w.ENV)
        need(0<len(p.stdout)<=12000,'BROWSER_OUTPUT')
        proof=json.loads(p.stdout)
        rt.emit('observation',{'browser':proof | {'exit':p.returncode}})
        return p.returncode,proof


@contextmanager
def strict_broker(root, seat):
    # Preserve existing install/state submounts across pivot_root. A plain self
    # bind hides them; don't change the pinned product broker or launcher.
    template=(QA/'tenant-departure/broker-root.sh').read_text(encoding='utf-8')
    old='mount --bind "$root" "$root"'
    need(template.count(old)==1,'BROKER_TEMPLATE')
    script=root/'broker-root.sh'
    # Trace can be enabled only for a distinct diagnostic fixture. It observes
    # fixed exec/mount path and exit; no credential buffers or network data.
    source=template.replace(old,'mount --rbind "$root" "$root"')
    if DIAG:
        anchor='exec /usr/bin/python3 -IB /usr/lib/weyai-de/tenant-service/tenant_activation.py "$@"'
        need(source.count(anchor)==1,'BROKER_TRACE_TEMPLATE')
        trace='trace=execve,execveat,mount,exit_group,mkdir,openat,newfstatat'
        detail='-s 0' if DIAG=='diagnose-start' else '-e trace-fds=1 -s 220'
        if DIAG=='diagnose-turn':
            # Record only failed kernel calls with raw numeric arguments; never
            # capture SDK stdout, message text, auth frames or file contents.
            trace='trace=write,writev,pwrite64,fallocate,ftruncate,clone,clone3,mmap,openat,fsync,fdatasync'
            detail='-e status=failed -e raw=all -s 0'
        source=source.replace(anchor,f'exec /usr/bin/strace -q -f {detail} -o /tmp/start.trace -e {trace} '+anchor[5:])
    f.private_file(script,source.encode(),0o400)
    here=f.HERE
    f.HERE=root
    try:
        with seat.broker(True):
            if DIAG:
                from tenant_retire import children
                matching=[pid for pid in children(seat.proc.pid) if (Path(f'/proc/{pid}')/'root/etc/passwd').is_file()]
                need(len(matching)==1,'DIAGNOSTIC_BROKER_PID')
                seat.broker_pid=matching[0]
            else:
                seat.broker_pid=seat.proc.pid
            inner=Path(f'/proc/{seat.broker_pid}/root')/seat.base.relative_to(seat.jail)
            leaves=[(seat.base,inner),(seat.slot,inner/seat.key),
                    (seat.slot/seat.digest/'onboarding-config.json',inner/seat.key/seat.digest/'onboarding-config.json'),
                    (seat.base/'r',inner/'r')]
            for outer,visible in leaves:
                need(f.identity(outer)==f.identity(visible),'STRICT_BROKER_INODE_VIEW')
            rt.emit('observation',{'strict_broker_inode_view':dict(base=f.identity(inner),slot=f.identity(inner/seat.key),
                       config=f.identity(leaves[2][1]),state_parent=f.identity(inner/'r'))})
            yield
    finally:
        f.HERE=here


def launch_and_chat(root, store, seat, profile, im, requests):
    f.activation.ACTOR=ADMIN
    rt.mark('private_native_cumora')
    need(im.sql(im.dm)==im.view(OWNER,im.dm)==[],'ROOM_NOT_EMPTY')
    device,token=rt.w.enrolled(im,dict(tenant=WORKSPACE,employee=EMPLOYEE,host=HOST))
    baseline=rt.device_state(im,device)
    need(baseline['employee']==EMPLOYEE and baseline['workspace']==WORKSPACE and baseline['devices']==1 and rt.heartbeat_count(im)==0,'DEVICE_BASELINE')
    with rt.model(SimpleNamespace(fields=profile), (token,*im._tokens.values()), requests) as model_port:
        seat.delivery=Delivery(store,seat)
        seat.register(device,token,im.dm,im.port,model_port)
        with strict_broker(root,seat):
            rt.mark('strict_start_and_browser')
            stop=Event()
            workers=[]
            def observe_worker():
                while not stop.wait(.1):
                    if not (seat.state/'online.sock').is_socket():continue
                    try:
                        from copy import copy
                        observed=copy(seat)
                        observed.proc=SimpleNamespace(pid=seat.broker_pid)
                        worker=f.worker_identity(observed)
                        slot=Path(f"/proc/{worker['pid']}/root/profile-slot")
                        real=f.identity(slot/seat.digest/'onboarding-config.json')
                        need(f.identity(slot)==f.identity(seat.slot) and real==f.identity(seat.slot/seat.digest/'onboarding-config.json')
                             and rt.w.file_sha(slot/seat.digest/'onboarding-config.json')==seat.digest
                             and os.statvfs(slot).f_flag&os.ST_RDONLY,'WORKER_ORIGINAL_WINDOWS_INSTALL')
                        workers.append(worker | {'signed_config':real,'digest':seat.digest,'target':seat.approval['target'],
                                                 'config_mount_readonly':True})
                        return
                    except (OSError,ValueError):continue
            observer=Thread(target=observe_worker,daemon=True)
            observer.start()
            try:
                with f.activation.console_server(seat.delivery) as (console,grant):
                    code,proof=browser(root,console,grant,seat,im)
            finally:
                stop.set()
                observer.join(8)
                need(not observer.is_alive(),'WORKER_OBSERVER_STOP')
                rt.emit('observation',{'receiver_calls':seat.receipts})
                rt.emit('observation',{'read_only_reconciliation':dict(sql=im.sql(im.dm),member=im.view(OWNER,im.dm),
                                 initial_heartbeat=baseline,actual_heartbeat=rt.device_state(im,device),
                                 successful_heartbeats=rt.heartbeat_count(im))})
                if workers:
                    rt.emit('observation',{'worker':workers[0]})
                progress=seat.state/'progress.sqlite'
                if progress.is_file():
                    with closing(sqlite3.connect(progress.as_uri()+'?mode=ro',uri=True)) as db:
                        rt.emit('observation',{'worker_sql':dict(claimed=[r[0] for r in db.execute('SELECT id FROM claims')],
                            anchor=[r[0] for r in db.execute('SELECT id FROM anchor')])})
            if DIAG=='diagnose-turn':
                facts_path=seat.state/'qa-turn-facts.json'
                if facts_path.is_file() and facts_path.stat().st_size<12000:
                    rt.emit('observation',{'turn_facts':json.loads(facts_path.read_bytes())})
            if code and proof.get('stage')=='live_gate':
                paths={'workspace':seat.state,'status':seat.state/'online.sock','lock':seat.state/'worker.lock',
                       'progress':seat.state/'progress.sqlite'}
                facts={k:p.exists() for k,p in paths.items()}
                from tenant_retire import children
                def tree(pid,depth=0):
                    if depth>=7:return []
                    try:
                        p=Path(f'/proc/{pid}')
                        return [dict(pid=pid,comm=(p/'comm').read_text().strip()[:32],children=[v for child in children(pid) for v in tree(child,depth+1)])]
                    except (OSError,ValueError):return []
                facts['tree']=tree(seat.proc.pid)
                facts['intent_files']=len(list(seat.registry.glob(seat.key+'-*.request')))
                rt.emit('observation',{'strict_diagnostic':facts})
            if DIAG:
                trace=seat.jail/'tmp/start.trace'
                if trace.is_file() and trace.stat().st_size<=4_000_000:
                    lines=trace.read_text(errors='replace').splitlines()
                    if DIAG=='diagnose-turn':
                        from collections import Counter
                        errors=Counter(m[1]+':'+m[2] for line in lines if (m:=re.search(r'\b(write|writev|pwrite64|fallocate|ftruncate|mmap|openat|clone3?|fsync|fdatasync)\(.*?= -1 (ENOSPC|EDQUOT|ENOMEM|EAGAIN|EFBIG|EACCES)\b',line)))
                        rt.emit('observation',{'resource_errors':dict(errors)})
                    else:
                        selected=[s for s in lines if ('mount(' in s or 'execve(' in s or 'exit_group(' in s or
                                'mkdir(' in s or '/profile-slot' in s or '/.weyai-de-profiles' in s) and len(s)<500]
                        rt.emit('observation',{'strict_trace':selected[-65:]})
                if DIAG=='diagnose-start':raise ValueError('DIAGNOSTIC_START_ONLY')
            if code:
                stage=proof.get('stage','unknown')
                if re.fullmatch('[a-z_]{1,45}',stage): rt.mark('browser_'+stage)
                raise ValueError(proof.get('error','BROWSER_FAILURE'))
            need(len(workers)==1,'WORKER_IDENTITY_BEFORE_TURN')
            want=dict(tenant=f.ORG,workspace=WORKSPACE,employee=EMPLOYEE,computer=device,
                      revision=1,digest=seat.digest,room=im.dm,heartbeat=True,im_online=True)
            statuses=[r for r in seat.receipts if r['op']=='presence']
            need(statuses and seat.ready()==want and sum(r['op']=='activate' for r in seat.receipts)==1,'SINGLE_STRICT_BOOT')
            need(rt.heartbeat_count(im)>=1 and rt.device_state(im,device)['last_seen']>baseline['last_seen'],'HEARTBEAT_SQL')
            rt.mark('quote_storage_join')
            rows=im.sql(im.dm)
            need(rows==im.view(OWNER,im.dm)==[
                dict(id=proof['origin'],room=im.dm,author=OWNER,body=rt.QUESTION,quote=None),
                dict(id=proof['reply'],room=im.dm,author=EMPLOYEE,body=rt.ANSWER,quote=proof['origin'])], 'NATIVE_SQL_QUOTE')
            _,page=im._api(OWNER,f'/api/conversations/{im.dm}/messages?limit=100')
            need({k:page[1]['quoted'][k] for k in ('id','sequence','authorId','kind','body')}==
                 {k:page[0][k] for k in ('id','sequence','authorId','kind','body')},'NATIVE_EXPANDED_QUOTE')
            need(len(requests)==1 and requests[0]['status']=='accepted' and proof['message_posts']==1,'ONE_BROWSER_AND_MODEL_REQUEST')
            rt.emit('observation',{'transcript':rows,'native_ready':want,'runtime_archive_sha256':rt.ARCHIVE_SHA})
        need(f.worker_gone(workers[0]),'PRIVATE_WORKER_STILL_LIVE')
        rt.emit('observation',{'worker_gone':True})


def main(action,nonce,rel,mode):
    global DIAG
    need(mode in ('accept','diagnose-start','diagnose-turn'),'GUEST_MODE')
    DIAG=mode if mode.startswith('diagnose-') else False
    rt.seats.preflight()
    rt.mark('private_launcher_admission')
    scope=f'/system.slice/weyai-tenant-runtime-{nonce}.scope'
    need(action=='accept' and re.fullmatch('[a-f0-9]{16}',nonce) and
         re.fullmatch(r'qa/validation/tenant-windows-chat/private-'+nonce+r'-[a-z0-9_]+',rel) and
         Path('/proc/self/cgroup').read_text().strip()=='0::'+scope and
         Path('/sys/fs/cgroup'+scope,'memory.swap.max').read_text().strip()=='0','SCOPE')
    handoff_dir=ROOT/rel
    actual=Path('/tmp/windows-profile-import')
    handoff=json.loads((handoff_dir/'handoff.json').read_bytes())
    f.ORG='windows-chat-'+nonce
    need(handoff['source_nonce']==nonce and handoff['approval']['target']['tenant']==f.ORG and
         handoff['approval']['target']['employee']==EMPLOYEE and handoff['namespace_import']==str(actual),'HANDOFF_BINDING')
    os.environ['PATH']=str(rt.seats.NODE.parent)+':'+os.environ['PATH']
    calls=[]
    try:
        with TemporaryDirectory(prefix='tenant-win-chat-',dir='/tmp') as temp:
            root=Path(temp)
            jail=root/'broker'
            jail.mkdir(mode=0o755)
            jail.chmod(0o755)
            try:
                rt.mark('original_install')
                sql=handoff_dir/'control.sqlite'
                need(rt.w.file_sha(sql)==handoff['control_sha'],'WINDOWS_CONTROL_DIGEST')
                shutil.copyfile(sql,root/sql.name)
                signer=handoff['signer_dir']
                need(re.fullmatch('[a-f0-9]{64}',signer),'WINDOWS_SIGNER_DIR')
                leaf=Path('profile-signers')/signer/'ed25519.pk8'
                original=(handoff_dir/leaf).read_bytes()
                need(0<len(original)<=256 and rt.sha(original)==handoff['signer_sha'],'WINDOWS_SIGNER_DIGEST')
                (root/leaf.parent).mkdir(parents=True,mode=0o700)
                f.private_file(root/leaf,original)
                store=Employees(root/sql.name)
                seat,profile=materialize(jail,actual,handoff)
                delivery=Delivery(store,seat)
                need(delivery.status(ADMIN,f.ORG,EMPLOYEE)==dict(state='config_installed',observed=seat.installed) and
                     seat.call('inspect',seat.approval['target'],1,seat.digest)==seat.installed,'WINDOWS_INSTALL_FRESH_READBACK')
                need(delivery._sign(f.ORG,'enroll')['public']==seat.approval['public'],'WINDOWS_SIGNER_PUBLIC_MATCH')
                rt.mark('native_startup')
                with native_company() as im:
                    launch_and_chat(root,store,seat,profile,im,calls)
            finally:
                for p in (jail/'seats'/f'departure-qa-{UID}'/'.weyai-de-profiles/r',
                          jail/'seats'/f'departure-qa-{UID}'/'.weyai-de-profiles'):
                    if os.path.ismount(p): sp.run(['/usr/bin/umount','--',str(p)],check=True,timeout=10,stderr=sp.DEVNULL)
        need(not Path(temp).exists(),'PRIVATE_STATE_NOT_REMOVED')
    finally:
        rt.emit('observation',{'model':dict(kind='scripted loopback peer',requests=calls,external_calls=0,paid_calls=0)})
    rt.emit('result',dict(status='PASS', formal_release=False, im_source='c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b',
                          install_transport='Windows WslTarget', activation_transport='private WSL nonroot production receiver',
                          launcher='strict production', launch_browser='WSL Chrome'))


if __name__=='__main__':
    dep=f.load('_windows_chat_net_driver',QA/'tenant-departure/scenario.py')
    dep.main=main
    try:
        dep.run_in_seat_network(*sys.argv[1:])
    except Exception as exc:
        rt.emit('error',dict(stage=rt.phase,code=rt.safe_code(exc),sites=[f'{Path(fr.filename).name}:{fr.lineno}' for fr in traceback.extract_tb(exc.__traceback__)[-7:]]))
        sys.exit(2)
