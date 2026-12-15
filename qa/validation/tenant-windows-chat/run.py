"""Windows -> actual WslTarget -> one isolated strict-launch / Cumora scenario."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import subprocess as sp
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
QA = HERE.parent
sys.path[:0] = [str(ROOT/'de-server/tenant'), str(QA/'release-web')]
from seat_fixture import WSL_ENV, _check_cleanup
from employees import Employees
from tenant_delivery import Delivery, WslTarget
from windows_ui import install, need

USER = 'nobody'  # existing system non-login UID; no home/account edits
OWNER, EMPLOYEE, WORKSPACE, ACTOR, HOST = 'A-backup', 'A-sales', 'A', 'qa-chat-admin', 'A-test-linux'
RECEIVER = 'de-client/distribution/tenant_profile_receiver.py'
SOURCES = [*HERE.glob('*.py'), *HERE.glob('*.mjs'), *(ROOT/'de-server/tenant').glob('*.py'),
           *(ROOT/'de-server/tenant'/f for f in ('app.js','app.css','index.html')),
           ROOT/RECEIVER, ROOT/'de-server/release/tenant_signer.mjs',
           *(ROOT/'de-client/service'/f for f in ('tenant_activation.py','tenant_launch.py','tenant_worker.py','retained_turn.py','tenant_retire.py','tenant_im_departure.py')),
           ROOT/'de-client/employee/employee.py', ROOT/'de-client/employee/engine.py', ROOT/'de-im/upstream.lock.json',
           *[p for d in ('tenant-runtime','tenant-activation','tenant-departure','a02-web','g01','a04-owner', 'release-web')
             for p in (QA/d).iterdir() if p.is_file() and p.suffix in ('.py','.sh','.ts')]]


def sha(p):
    with p.open('rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()


def files(sources):
    return {p.relative_to(ROOT).as_posix():sha(p) for p in sorted(set(sources))}


def profile(nonce):
    return dict(name='Tenant Chat QA '+nonce, owner=OWNER, host=HOST, groups=[], skills=[], plugins=[],
                soul=f'Tenant soul {nonce}: you are the synthetic sales liaison.',
                agent=f'Tenant agent {nonce}: acknowledge this test in Chinese.',
                rules=f'Tenant rules {nonce}: reply with one plain-text sentence.',
                memory=f'TENANT_PRIVATE_MEMORY_{nonce.upper()}')


def stat_wsl(prefix, path):
    line = sp.check_output(prefix+['/usr/bin/stat','-c','%d:%i:%u:%a','--',path],timeout=10).decode().strip()
    dev, inode, uid, mode = line.split(':')
    need(int(uid)==65534,'NONROOT_OWNER')
    return dict(dev=int(dev),inode=int(inode),uid=int(uid),mode=int(mode,8))


def shell(nonce, base, rel, mode):
    source = (QA/'a02-web/namespace.sh').read_text(encoding='utf-8')
    entry = 'qa/validation/a02-web/scenario.py "$1"'
    mount = 'mount -t tmpfs -o noswap,size=1536m,nodev,nosuid,mode=1777 tmpfs /tmp'
    need(source.count(entry)==source.count(mount)==1 and re.fullmatch(r'/tmp/weyde-profile-[A-Za-z0-9]{10}',base)
         and re.fullmatch(r'qa/validation/tenant-windows-chat/private-[a-f0-9]{16}-[a-z0-9_]+',rel),'NAMESPACE_INPUT')
    # Keep only an fd to our fresh real WSL directory while the guest shadows /tmp.
    # There is no privileged receiver proxy, shell endpoint, or shared /run change.
    source = source.replace(mount, f'''exec 9< {base}
{mount}
install -d -m700 /tmp/windows-profile-import
mount --bind /proc/1/fd/9 /tmp/windows-profile-import
exec 9<&-
'''.rstrip())
    return source.replace(entry, f'qa/validation/tenant-windows-chat/guest.py "$1" {nonce} {rel} {mode}').encode()


def safe(exc):
    code = getattr(exc,'code',None) or str(exc)
    return code if re.fullmatch(r'[A-Z][A-Z0-9_]{2,100}',code) else type(exc).__name__


def run(mode):
    need(os.name=='nt' and sys.dont_write_bytecode and __debug__,'WINDOWS_PYTHON_B_REQUIRED')
    nonce=secrets.token_hex(8)
    dest=HERE/'evidence'/nonce
    dest.mkdir(parents=True)
    print(dest.relative_to(ROOT).as_posix(),flush=True)
    org='windows-chat-'+nonce
    unit=f'weyai-tenant-runtime-{nonce}.scope'
    paths=files(SOURCES)
    record=dict(nonce=nonce, scope=unit, mode=mode, source_sha256=paths, phases=[], observations={},
                windows={}, cleanup={}, first_unpassed='admission', full_pass=False)
    binary=str(Path(os.environ['SystemRoot'])/'System32/wsl.exe')
    user=[binary,'-d','Ubuntu-22.04','-u',USER,'--cd','/','--exec']
    root=[binary,'-d','Ubuntu-22.04','-u','root','--cd',str(ROOT),'--exec',*WSL_ENV]
    base=namespace=None
    scope_attempted=False
    proof=record['windows']
    try:
        need(sp.check_output(user+['/usr/bin/id','-u'],timeout=10).strip()==b'65534','WSL_SYSTEM_UID')
        base=sp.check_output(user+['/usr/bin/mktemp','-d','/tmp/weyde-profile-XXXXXXXXXX'],timeout=10).decode().strip()
        need(re.fullmatch(r'/tmp/weyde-profile-[A-Za-z0-9]{10}',base),'PRIVATE_DIRECTORY')
        proof['wsl']={'distro':'Ubuntu-22.04','user':USER,'base':base,'transport':'unmodified WslTarget'}
        with tempfile.TemporaryDirectory(dir=HERE,prefix=f'private-{nonce}-') as tmp:
            tmp=Path(tmp)
            p=profile(nonce)
            store=Employees(tmp/'control.sqlite')
            store.provision(org,'Windows Chat QA',WORKSPACE,ACTOR)
            store.resource(org,'owner',OWNER,'QA ordinary member')
            store.resource(org,'host',HOST,'QA WSL seat')
            delivery=Delivery(store,WslTarget(USER,base=base))
            record['first_unpassed']='windows_console'
            approval, installed=install(store,ACTOR,org,EMPLOYEE,p,delivery,tmp/'chrome',proof)
            record['first_unpassed']='signed_install_identity'
            pin=approval['authorized']
            key=hashlib.sha256(json.dumps([org,EMPLOYEE],separators=(',',':')).encode()).hexdigest()
            slot=f'{base}/{key}'
            proof['inodes']={'base':stat_wsl(user,base),'slot':stat_wsl(user,slot),
                             'config':stat_wsl(user,f'{slot}/{pin}/onboarding-config.json')}
            need(installed['target']==approval['target'] and installed['revision']==1 and installed['config_sha256']==pin,'WINDOWS_INSTALL_BINDING')
            with closing(sqlite3.connect(store.path.as_uri()+'?mode=ro',uri=True)) as db:
                need(db.execute('PRAGMA integrity_check').fetchone()==('ok',),'CONTROL_SQL_INTEGRITY')
                row=db.execute('SELECT org,employee,rev,sha,state FROM profile_jobs').fetchall()
                need(row==[(org,EMPLOYEE,1,pin,'config_installed')],'CONTROL_SQL_BINDING')
            proof['control_sql']=[dict(org=org,employee=EMPLOYEE,revision=1,digest=pin,state=row[0][-1])]
            if mode == 'install-only':
                record['first_unpassed']='strict_launcher_not_run'
            else:
                record['first_unpassed']='private_launcher_admission'
                # Carry only the freshly authored SQLite/control key into the trusted QA scope;
                # the already-installed seat files are NOT copied or reinstalled.
                key_files=list((tmp/'profile-signers').glob('*/ed25519.pk8'))
                need(len(key_files)==1,'SINGLE_TEST_SIGNER')
                frame=dict(approval=approval,installed=installed,inodes=proof['inodes'],
                           control_sha=sha(store.path), signer_sha=sha(key_files[0]), signer_dir=key_files[0].parent.name,
                           namespace_import='/tmp/windows-profile-import', source_nonce=nonce)
                (tmp/'handoff.json').write_text(json.dumps(frame),encoding='utf-8')
                proof['control_handoff_sha256']=frame['control_sha']
                rel=tmp.relative_to(ROOT).as_posix()
                script=shell(nonce,base,rel,mode)
                argv=[*root,'/usr/bin/systemd-run','--quiet','--scope','--unit='+unit,
                      '--property=MemorySwapMax=0','--property=RuntimeMaxSec=360s','--property=TimeoutStopSec=5s','--',
                      '/usr/bin/unshare','--mount','--uts','--pid','--fork','--kill-child','--ipc','--net','--mount-proc',
                      '--','/bin/bash','-s','--','accept']
                scope_attempted=True
                try:
                    proc=sp.run(argv,input=script,cwd=ROOT,capture_output=True,timeout=390)
                    record['scope_exit']=proc.returncode
                except sp.TimeoutExpired as exc:
                    proc=exc
                    record['scope_timeout']=True
                for line in (proc.stdout or b'').decode(errors='replace').splitlines():
                    if re.fullmatch(r'@namespace mnt:\[\d+\]',line):
                        namespace=line.split()[1]
                        record['mount_namespace']=namespace
                    elif re.fullmatch(r'@phase [a-z_]{1,60}',line):
                        record['phases'].append(line.split()[1])
                    elif line.startswith(('@error ','@result ','@observation ')) and len(line)<=32768:
                        tag,raw=line.split(' ',1)
                        data=json.loads(raw)
                        if tag=='@observation': record['observations'].update(data)
                        else: record[tag[1:]]=data
                record['first_unpassed']=record.get('error',{}).get('stage',record['first_unpassed'])
                if record.get('scope_exit')==0 and record.get('result',{}).get('status')=='PASS' and namespace:
                    record['first_unpassed']=None
                elif 'error' not in record:
                    record['shell_diagnostic']=[line for line in (proc.stderr or b'').decode(errors='replace').splitlines()
                                                if re.fullmatch(r'a02-namespace line=\d+ exit=\d+|mount: /tmp/windows-profile-import: [A-Za-z .]+',line)]
        record['cleanup']['windows_temp_absent']=not tmp.exists()
    except (Exception, KeyboardInterrupt) as exc:
        record['exception']={'code':safe(exc)}
    finally:
        if scope_attempted:
            try:
                _check_cleanup(root,unit,namespace)
                record['cleanup']['scope_verified']=True
            except (Exception, KeyboardInterrupt) as exc:
                record['cleanup']['scope_error']=safe(exc)
        if base and re.fullmatch(r'/tmp/weyde-profile-[A-Za-z0-9]{10}',base):
            try:
                sp.run(user+['/bin/rm','-rf','--',base],check=True,timeout=15)
                record['cleanup']['wsl_install_absent']=sp.run(user+['/usr/bin/test','!','-e',base],timeout=10).returncode==0
            except (Exception, KeyboardInterrupt) as exc:
                record['cleanup']['wsl_install_error']=safe(exc)
        if 'tmp' in locals():
            record['cleanup']['windows_temp_absent']=not tmp.exists()
        record['sources_unchanged']=files(SOURCES)==paths
        clean=all(record['cleanup'].get(k) is True for k in ('wsl_install_absent','windows_temp_absent')) and (
            not scope_attempted or record['cleanup'].get('scope_verified') is True)
        record['full_pass']=mode=='accept' and record['first_unpassed'] is None and clean and record['sources_unchanged']
        ok=record['full_pass'] or (mode=='install-only' and record['first_unpassed']=='strict_launcher_not_run' and clean and record['sources_unchanged'])
        if not clean and record['first_unpassed'] is None:
            record['first_unpassed']='cleanup'
        record['exit']=0 if ok else 2
        (dest/'receipt.json').write_text(json.dumps(record,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
    print(json.dumps(dict(exit=record['exit'],full_pass=record['full_pass'],first_unpassed=record['first_unpassed'],error=record.get('error') or record.get('exception'),cleanup=record['cleanup'])),flush=True)
    return record['exit']


if __name__=='__main__':
    if len(sys.argv)!=2 or sys.argv[1] not in ('accept','install-only','diagnose-start','diagnose-turn'):
        raise SystemExit('usage: python -B qa/validation/tenant-windows-chat/run.py <accept|install-only|diagnose-start|diagnose-turn>')
    sys.exit(run(sys.argv[1]))
