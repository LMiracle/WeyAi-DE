"""One explicit launch: only the previously issued .deb supplies the application tree."""
import hashlib,io,json,os,re,subprocess as sp,sys,tarfile,traceback
from pathlib import Path
HERE=Path(__file__).resolve().parent;QA=HERE.parent;ROOT=HERE.parents[2];sys.path.insert(0,str(QA/'tenant-group-launch'));import launch_case as fixture
rt=fixture.rt;need=rt.need;mount=fixture.mount
ARCH=ROOT/'qa/verification/runs/tenant.group-package-build.v1/2b61e87dc13fecaaebb21a0bbf6149ba18edd43bd0ce6582eb4fd908c245c8ca/weyai-de-group-console_0.1.0~pilot1-1_amd64.deb';META=ROOT/'qa/verification/runs/tenant.group-package-build.v1/2b61e87dc13fecaaebb21a0bbf6149ba18edd43bd0ce6582eb4fd908c245c8ca/artifact.json';PIN='ba26a8a78c07390ec221c1f8ceb69d023dcc9ff9ce1610dece0ae5d9a2c8816b'
NAME='weyai-de-group-console';APP=Path('/usr/lib/weyai-de');PKGROOT=Path('/var/lib/qa-group-deb-target');ENV={'PATH':'/usr/sbin:/usr/bin:/sbin:/bin','LC_ALL':'C','SYSTEMD_OFFLINE':'1','DEBIAN_FRONTEND':'noninteractive'}
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()

def cmd(*args):
    p=sp.run(list(map(str,args)),env=ENV,stdin=sp.DEVNULL,stdout=sp.PIPE,stderr=sp.DEVNULL,timeout=30);need(p.returncode==0,'DEBIAN_TOOL_FAILED');return p.stdout.decode().strip()

def package_install():
    need(os.getpid()==1 and os.geteuid()==0 and cmd('stat','-f','-c','%T','/var/lib')=='tmpfs' and not APP.exists(),'UNSAFE_TARGET');need(sha(ARCH)==PIN,'ARCHIVE_CHANGED');meta=json.loads(META.read_bytes());need(meta['sha256']==PIN and meta['filename']==ARCH.name and ARCH.stat().st_size==meta['size'],'ARTIFACT_ID');ctrl=sp.check_output(['dpkg-deb','--ctrl-tarfile',str(ARCH)],timeout=12)
    with tarfile.open(fileobj=io.BytesIO(ctrl)) as a:need({e.name for e in a if not e.isdir()}=={'./control','./md5sums'},'HOOKS_NOT_ALLOWED')
    PKGROOT.mkdir(mode=0o755);pkgdb=PKGROOT/'var/lib/dpkg';pkgdb.mkdir(parents=True);(pkgdb/'status').write_bytes(Path('/tmp/deps-for-pinned-group.status').read_bytes());cmd('dpkg','--root='+str(PKGROOT),'--no-triggers','-i',ARCH);q=cmd('dpkg-query','--admindir='+str(pkgdb),'-W','-f=${Status}|${Version}|${Architecture}',NAME);need(q=='install ok installed|0.1.0~pilot1-1|amd64','DPKG_STATUS');need(not cmd('dpkg','--root='+str(PKGROOT),'--verify',NAME),'DPKG_VERIFY');owned=set(cmd('dpkg-query','--admindir='+str(pkgdb),'-L',NAME).splitlines());want=meta['payload'];need(all('/'+n in owned and sha(PKGROOT/n)==v for n,v in want.items()),'PKG_PAYLOAD');need(sha(PKGROOT/'usr/share/doc'/NAME/'employee-group-membership-read.patch')==sha(ROOT/'de-im/patches/employee-group-membership-read.patch'),'IM_PATCH_DRIFT')
    # Only create a mount point in the private namespace. No product source is copied.
    overlay=PKGROOT/'mountpoints';(overlay/'weyai-de').mkdir(parents=True);overlay.chmod(0o755);(overlay/'weyai-de').chmod(0o755);mount('-t','overlay','-o',f'ro,lowerdir={overlay}:/usr/lib','overlay','/usr/lib');real=PKGROOT/APP.relative_to('/');mount('--bind',real,APP);mount('-o','remount,bind,ro',APP);need(os.statvfs(APP).f_flag&os.ST_RDONLY,'APP_NOT_READ_ONLY');files={n:v for n,v in want.items() if n.startswith('usr/lib/weyai-de/')};need(all((PKGROOT/n).samefile(Path('/')/n) and sha(Path('/')/n)==v for n,v in files.items()),'APP_MOUNT_DRIFT');cmd('setpriv','--reuid=postgres','--regid=postgres','--clear-groups','--','/usr/lib/postgresql/16/bin/initdb','--version');cmd('setpriv','--reuid=65534','--regid=65534','--clear-groups','--','/usr/bin/test','-r',str(APP/'tenant-console/manage.py'));rt.emit('observation',dict(package=dict(archive_sha256=PIN,bytes=ARCH.stat().st_size,status=q,installed_and_mounted_files=len(files),read_only=True,package_owned=True,rebuilt=False)));return files

def private_registry(tmp):
    etc=tmp/'launch-etc';reg=etc/'weyai-de/tenant-runtime'
    for d in (etc,reg.parent,reg):d.mkdir();d.chmod(0o700 if d==reg else 0o755)
    accounts=Path('/etc/passwd').read_text();need('qa-group-reader:' not in accounts,'ACCOUNT_EXISTS');(etc/'passwd').write_text(accounts+'qa-group-reader:x:61124:65534:qa:/home/qa-group-reader:/bin/false\n');(etc/'passwd').chmod(0o444);mount('-t','overlay','-o',f'ro,lowerdir={etc}:/etc','overlay','/etc');return reg

def main(mode,nonce):
    rt.seats.preflight();need(mode=='accept' and re.fullmatch('[0-9a-f]{16}',nonce) and Path('/proc/self/cgroup').read_text().strip()=='0::/system.slice/weyai-tenant-runtime-'+nonce+'.scope','SCOPE');rt.mark('pinned_deb_install');files=package_install()
    entries={'launcher':'/usr/lib/weyai-de/tenant-service/tenant_group_launch.py','console':'/usr/lib/weyai-de/tenant-console/manage.py','reader':'/svc/membership_channel.py'};uids={'launcher':0,'console':61122,'reader':61124}
    def check_processes(pid,tree):
        facts={}
        for ident in tree:
            proc=Path('/proc')/str(ident);argv=(proc/'cmdline').read_bytes().split(b'\0',3);role=next((k for k,v in entries.items() if len(argv)>=3 and argv[:3]==[b'/usr/bin/python3',b'-IB',v.encode()]),None)
            if role is None:continue
            need(role not in facts and proc.stat().st_uid==uids[role],'PROCESS_ROLE');logical=entries[role];packaged=logical.lstrip('/') if role!='reader' else 'usr/lib/weyai-de/tenant-service/membership_channel.py';view=proc/'root'/logical.lstrip('/');need(view.samefile(PKGROOT/packaged) and sha(view)==files[packaged],'PROCESS_NOT_PACKAGE_FILE');facts[role]=dict(path=logical,package_file=packaged,uid=uids[role],sha256=files[packaged],same_inode=True)
            if role=='reader':
                for name in ('tenant_membership.py','tenant_worker.py','tenant_profile_receiver.py','employee.py','engine.py'):
                    x=proc/'root'/'svc'/name;dest='usr/lib/weyai-de/tenant-service/'+name;need(x.samefile(PKGROOT/dest) and sha(x)==files[dest],'READER_MOUNT_DRIFT')
        need(set(facts)==set(entries),'PROCESS_SET');rt.emit('observation',{'package_processes':facts})
    def browser(tmp,entry,groups,reg):
        pins={u:files['usr/lib/weyai-de/tenant-console/'+n] for u,n in [('/','index.html'),('/app.js','app.js'),('/app.css','app.css')]};return fixture.browser(tmp,entry,groups,reg,asset_pins=pins)
    fixture.main(mode,nonce,setup_files=private_registry,check_processes=check_processes,ui_driver=browser)

if __name__=='__main__':
    try:main(*sys.argv[1:])
    except Exception as exc:
        rt.emit('error',dict(stage=rt.phase,code=rt.safe_code(exc),sites=[f'{Path(f.filename).name}:{f.lineno}' for f in traceback.extract_tb(exc.__traceback__)[-5:]]));sys.exit(2)
