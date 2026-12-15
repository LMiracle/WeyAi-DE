"""Private PID1; launch the two actual programs, then drive the delivered session in Chrome."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import json,os,re,select,shutil,socket,subprocess as sp,sys,traceback,sqlite3
from contextlib import closing
HERE=Path(__file__).resolve().parent;QA=HERE.parent;ROOT=HERE.parents[2];sys.path[:0]=[str(QA/'tenant-group-membership'),str(QA/'tenant-runtime')];from membership_case import install_test_overlay,rt
w=rt.w;need=rt.need

def mount(*args):sp.run(['/usr/bin/mount',*map(str,args)],check=True,timeout=10,stderr=sp.DEVNULL)
def fixed_files(tmp):
    # Only a nested private mount namespace; the actual /usr and /etc are never written.
    lib=tmp/'launch-lib';svc=lib/'weyai-de/tenant-service';ctl=lib/'weyai-de/tenant-console';etc=tmp/'launch-etc';reg=etc/'weyai-de/tenant-runtime'
    for d in (lib,svc.parent,svc,ctl,etc,reg.parent,reg):d.mkdir(mode=0o755);d.chmod(0o700 if d==reg else 0o755)
    for n,f in (rt.SVC_SOURCES|{n:ROOT/'de-client/service'/n for n in ['tenant_launch.py','tenant_activation.py','tenant_group_launch.py']}|{n:ROOT/'de-client/group'/n for n in ['membership_channel.py','tenant_membership.py']}).items():shutil.copyfile(f,svc/n);(svc/n).chmod(0o444)
    for f in (ROOT/'de-server/tenant').iterdir():
        if f.suffix in ('.py','.html','.js','.css'):shutil.copyfile(f,ctl/f.name);(ctl/f.name).chmod(0o444)
    # Preserve existing private passwd fixture and append one synthetic nonlogin account.
    accounts=Path('/etc/passwd').read_text();need('qa-group-reader:' not in accounts,'ACCOUNT_EXISTS');(etc/'passwd').write_text(accounts+'qa-group-reader:x:61124:65534:qa:/home/qa-group-reader:/bin/false\n');(etc/'passwd').chmod(0o444)
    for target,upper in [('/usr/lib',lib),('/etc',etc)]:mount('-t','overlay','-o',f'ro,lowerdir={upper}:{target}','overlay',target)
    return reg

def browser(tmp,entry,groups,reg,*,asset_pins=None):
    source=(QA/'a02-web/im_start.sh').read_text();anchor='install -m644 "$here/im_ui_test.py" "$root/im_ui_test.py"';need(source.count(anchor)==1,'BROWSER_TEMPLATE');sh=tmp/'browser.sh';sh.write_text(source.replace(anchor,f'install -m644 "{HERE/"browser.py"}" "$root/im_ui_test.py"'));br=tmp/'br';br.mkdir();f=entry|dict(org=rt.TENANT,emp=rt.EMPLOYEE,groups=groups,digest=reg['digest'],revision=reg['revision']);
    if asset_pins is not None:f['asset_pins']=asset_pins
    z=sp.run(['/usr/bin/unshare','--mount','--propagation','private','--pid','--fork','--kill-child','/bin/bash',str(sh),'browser',str(br)],input=rt.encode(f),env=w.ENV,capture_output=True,timeout=80);need(0<len(z.stdout)<4096,'BROWSER_OUTPUT');v=json.loads(z.stdout);rt.emit('observation',{'browser':v|dict(exit=z.returncode)});need(z.returncode==0 and v.get('stage')=='done','BROWSER_STAGE');return v

def tree(pid):
    todo=[pid];seen={};
    while todo:
        k=todo.pop();p=Path('/proc')/str(k);raw=(p/'stat').read_text().rsplit(')',1)[1].split();seen[k]=raw[19];todo+=list(map(int,(p/'task'/str(k)/'children').read_text().split()))
    return seen

def main(mode,nonce,*,setup_files=fixed_files,check_processes=None,ui_driver=browser):
    need(mode=='accept' and re.fullmatch('[a-f0-9]{16}',nonce),'ENTRY');rt.seats.preflight();print('@namespace '+os.readlink('/proc/self/ns/mnt'),flush=True);cg='/system.slice/weyai-tenant-runtime-'+nonce+'.scope';need(Path('/proc/self/cgroup').read_text().strip()=='0::'+cg and Path('/sys/fs/cgroup'+cg,'memory.swap.max').read_text().strip()=='0','SCOPE');install_test_overlay();rt.mark('private_cumora')
    with TemporaryDirectory(dir='/tmp',prefix='launch-read-') as tmp,rt.native_company() as im:
        root=Path(tmp);room=im.group;_,v=im._api('A-backup','/api/conversations',method='POST',body={'title':'unjoined','members':['A-peer']},expected=201);other=im._id(v['id']);im._verify_room(other,'group',('A-backup','A-peer'));groups=[room,other];computer,token=w.enrolled(im,dict(tenant=rt.WORKSPACE,employee=rt.EMPLOYEE,host=rt.HOST));org,emp=rt.TENANT,rt.EMPLOYEE
        def sql():return im._query("""SELECT json_build_object('device',p.computer_id,'assignment',p.runtime_assignment_id,'groups',(SELECT json_agg(m.conversation_id ORDER BY m.conversation_id) FROM conversation_members m JOIN conversations g ON g.company_id=m.company_id AND g.id=m.conversation_id WHERE m.company_id=p.company_id AND m.participant_id=p.id AND g.kind='group'),'messages',(SELECT count(*) FROM messages WHERE company_id='A')) FROM participants p WHERE p.company_id='A' AND p.id='A-sales' AND p.kind='agent' AND p.departed_at IS NULL;""")
        before=sql();need(before['device']==computer and before['groups']==[room],'SQL_SCOPE');base=Path('/var/lib/qa-group-launch');base.mkdir(mode=0o755);base.chmod(0o755);control=base/'control';control.mkdir(mode=0o700);db=control/'control.sqlite';slot,reg=rt.install_profile(root,SimpleNamespace(fields=rt.Profile(nonce).fields|dict(groups=groups)),control_db=db)
        from employees import Employees
        from tenant_delivery import Delivery
        from runtime_gate import RuntimeGate
        store=Employees(db);store.grant(org,'local-operator','admin');RuntimeGate(Delivery(store)).register('qa-tenant-admin',org,emp,reg['digest'],computer,im.dm,f'http://127.0.0.1:{im.port}');os.chown(db,61122,65534);db.chmod(0o600);os.chown(control,61122,65534);db_before=db.read_bytes();key=rt.sha(rt.encode([org,emp]));home=Path('/home/qa-group-reader');p=home/'.weyai-de-profiles';leaf=p/key
        for d in (home,p,leaf):d.mkdir(mode=0o700);os.chown(d,61124,65534)
        mount('--bind',slot,leaf);mount('-o','remount,bind,ro',leaf);need(leaf.stat().st_ino==slot.stat().st_ino,'WRONG_INSTALL');regdir=setup_files(root);frame=reg|dict(computer=computer,room=im.dm,user='qa-group-reader',im_base=f'http://127.0.0.1:{im.port}',model_base='http://127.0.0.1:9/v1');approve=dict(format='de-group-console-launch/1',registration_sha256=rt.sha(rt.encode(frame)),assignment=before['assignment'],console_user='decontrol',db=str(db),netns=os.readlink('/proc/self/ns/net'),boot_id=Path('/proc/sys/kernel/random/boot_id').read_text().strip());
        for suf,raw in [('.json',rt.encode(frame)),('.device',token.encode()),('.group-console.json',rt.encode(approve))]:(regdir/(key+suf)).write_bytes(raw);(regdir/(key+suf)).chmod(0o600)
        # Overlayfs lower metadata may be cached; project the provisioned directory as its own read-only mount.
        dest=Path('/etc/weyai-de/tenant-runtime');mount('--bind',regdir,dest);mount('-o','remount,bind,ro',dest)
        wire=im._directory/'home/probe-wire';flag=im._directory/'home/probe-window';flag.touch(mode=0o400);os.chown(flag,65534,65534);im._api('A-backup','/api/auth/me');need(wire.read_text()=='other:200\n','OBSERVER');wire.unlink();rt.mark('trusted_launcher');cmd=['/usr/bin/python3','-IB','/usr/lib/weyai-de/tenant-service/tenant_group_launch.py',org,emp]
        with sp.Popen(cmd,stdin=sp.DEVNULL,stdout=sp.PIPE,stderr=sp.DEVNULL,env=w.ENV) as proc:
            try:
                need(select.select([proc.stdout],[],[],16)[0],'LAUNCH_TIMEOUT');raw=proc.stdout.readline(2049);need(0<len(raw)<2049,'NO_SESSION');entry=json.loads(raw);del raw;need(set(entry)=={'origin','grant'} and not wire.exists(),'NOT_PASSIVE');initial=tree(proc.pid);users={Path(f'/proc/{pid}').stat().st_uid for pid in initial};need({61124,61122}.issubset(users),'PRINCIPALS');
                if check_processes is not None:check_processes(proc.pid,initial)
                rt.mark('same_session_click');b=ui_driver(root,entry,groups,reg);need([x['group'] for x in b['rows']]==groups and [x['state'] for x in b['rows']]==['confirmed','unconfirmed'],'MEMBERSHIP');need(sql()==before and db.read_bytes()==db_before,'STATE_CHANGED');trace=wire.read_text().splitlines();need(trace==['assignment:200','runtime_identity:200','one_group:200','assignment:200','runtime_identity:200','one_group:404'],'WIRE');port=int(entry['origin'].rstrip('/').rsplit(':',1)[1]);del entry
            finally:
                if proc.poll() is None:proc.terminate()
                try:exit_code=proc.wait(12)
                except sp.TimeoutExpired:proc.kill();proc.wait();raise ValueError('SUPERVISOR_TIMEOUT')
        need(exit_code==0,'SUPERVISOR_EXIT');need(not any((p:=Path('/proc')/str(pid)/'stat').exists() and p.read_text().rsplit(')',1)[1].split()[19]==start for pid,start in initial.items()),'DESCENDANT_REMAINS');
        with socket.socket() as test:need(test.connect_ex(('127.0.0.1',port))!=0,'PORT_NOT_RELEASED')
        rt.emit('observation',{'launch':dict(reader_uid=61124,console_uid=61122,operator_browser_uid=61132,states=['confirmed','unconfirmed'],groups=groups,digest=reg['digest'],wire=trace,sql_unchanged=True,control_unchanged=True,exit=exit_code,listener_closed=True,children_reaped=True)})
    rt.mark('private_state_removed');need(not Path(tmp).exists(),'CLEANUP');rt.emit('result',dict(status='PASS',group_posts=0,model_calls=0,formal_release=False))

if __name__=='__main__':
    try:main(*sys.argv[1:])
    except Exception as exc:
        rt.emit('error',dict(stage=rt.phase,code=rt.safe_code(exc),sites=[f'{Path(f.filename).name}:{f.lineno}' for f in traceback.extract_tb(exc.__traceback__)[-5:]]));sys.exit(2)
