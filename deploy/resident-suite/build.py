"""Build a reproducible resident pilot from the verified v1.0 offline payload."""
import hashlib,json,zipfile,tempfile,sys
from pathlib import Path
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
BASE='58fd7ab8478a53184114a8f03c00bfc7e2e0219ba044a0ee59761b593e08f6f2'
INPUTS=['de-client/resident/employee_identity.py','de-server/resident/resident_web.py','de-client/resident/file_exchange.py','de-client/resident/file_tasks.py','de-im/resident/file_im.py','de-server/sales/sales_model.py','de-client/resident/agent_loop.py','de-client/resident/public_web.py','de-server/pilot/online_model.py','de-client/resident/machine.py','de-server/resident/installed.py', 'de-server/resident/start.py', 'de-client/resident/turn_host.py', 'de-server/pilot/resident_snapshot.py', 'de-server/pilot/seat.py', 'de-server/pilot/launch.py', 'de-server/pilot/maintenance.py', 'de-client/resident/resident_capability.py', 'de-client/resident/model_bridge.py', 'de-server/resident/admin.py', 'de-server/resident/console.html', 'de-server/resident/control.py', 'de-server/resident/directory_store.py', 'de-im/resident/resident_im.py']
def sha(data):return hashlib.sha256(data).hexdigest()
def digest(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def build():
    team='--team' in sys.argv
    dist=ROOT/'dist';base=dist/f'WeyAi-DE-v1.0-pilot-{BASE[:16]}.zip'
    if base.exists():
        if digest(base)!=BASE:raise ValueError('BASE_CHANGED')
        with zipfile.ZipFile(base) as z:
            files={n:z.read(n) for n in z.namelist() if not n.endswith('.cmd') and n not in ('manifest.json','menu.py','试用操作卡.md')}
    else:
        # Only pinned distribution bytes, never local state, configs or additional files.
        prior=dist/'Pilot-v1.2-cc8e92b6'
        raw=(prior/'manifest.json').read_bytes()
        if sha(raw)!='d1660bc3ff1d08a65763f615ccf6e06aac41aeed96c2cf28bacefc0bc029b522':raise ValueError('PRIOR_CHANGED')
        manifest=json.loads(raw);files={}
        if manifest['base']!=BASE:raise ValueError('BASE_CHANGED')
        for n,expected in manifest['files'].items():
            p=prior/n
            if p.resolve()!=p or sha(data:=p.read_bytes())!=expected:raise ValueError('INPUT_CHANGED: '+n)
            files[n]=data
    sys.path.insert(0,str(HERE))
    import runtime_kit
    for name,data in runtime_kit.windows():files['runtime/windows/'+name]=data
    for n in ('linux.tar.gz','linux.sha256'):files['dist/runtime-kit/'+n]=(dist/'runtime-kit'/n).read_bytes()
    files['de-client/resident/employee_runtime.py']=(ROOT/'de-client/resident/employee_runtime.py').read_bytes()
    for n in INPUTS:files[n]=(ROOT/n).read_bytes()
    for n in ('verify.py','试用操作卡.md'):files[n]=(HERE/n).read_bytes()
    import file_worker
    files.update(file_worker.worker())
    if team:
        for n in ['de-im/patches/employee-targeted-pair.patch','de-im/migrations/employee-targeted-pair.sql','de-client/resident/direct_peer.py','de-im/resident/team_member.py','de-server/resident/member.html','de-server/resident/team_start.py', 'de-server/resident/team_guest.py', 'de-client/resident/team_worker.py', 'de-im/resident/team_im.py', 'de-server/resident/team.html', 'de-server/resident/fleet.py', 'de-client/resident/group_process.py', 'de-client/resident/group_peer.py', 'de-client/resident/group_turn.py', 'de-im/migrations/resident-contribution.sql', 'de-im/patches/employee-resident-siblings.patch', 'de-client/group/addressing.mjs', 'de-client/group/frozen-routing.mjs', 'de-client/group/resident-route.mjs', 'de-im/patches/employee-group-membership-read.patch', 'de-im/patches/employee-group-events-read.patch', 'de-im/patches/employee-group-candidate-basis.patch', 'de-im/patches/employee-dual-version-reply.patch', 'de-im/patches/employee-group-write-scope.patch', 'de-im/patches/employee-team-contribution.patch', 'de-im/migrations/group-roster-clock.sql', 'de-im/migrations/group-reply-roster-guard.sql', 'de-server/resident/team_menu.py']:files[n]=(ROOT/n).read_bytes()
        files['团队试用.md']=(HERE/'团队试用.md').read_bytes()
    manifest=dict(version='1.3-pilot' if team else '1.2.1-pilot',base=BASE,files={n:sha(b) for n,b in files.items()})
    raw=json.dumps(manifest,sort_keys=True,indent=2).encode()
    files['manifest.json']=raw
    cmd=(ROOT/'Start-v1.2.cmd').read_text(encoding='ascii')
    guard='py -3 -IB -X utf8 verify.py '+sha(raw)+'\nif errorlevel 1 (pause & exit /b 2)\n'
    if cmd.count('py -3')!=1:raise ValueError('LAUNCHER')
    cmd=cmd[:cmd.index('if not defined WEY_DE_NODE_DIR')]+r'''set "PATH=%CD%\runtime\windows;%PATH%"
if not exist "runtime\windows\python.exe" (echo Runtime missing & exit /b 3)
'''+cmd[cmd.index('py -3'):]
    cmd=cmd.replace('py -3',guard+'py -3').replace('py -3',r'"runtime\windows\python.exe"')
    if team:
        cmd=cmd.replace('de-server/resident/start.py','de-server/resident/team_menu.py')
    files['Start-v1.3.cmd' if team else 'Start-v1.2.cmd']=cmd.replace('\n','\r\n').encode('ascii')
    with tempfile.TemporaryDirectory(dir=dist) as tmp:
        archive=Path(tmp)/'candidate.zip'
        with zipfile.ZipFile(archive,'x') as z:
            for n,b in sorted(files.items()):
                info=zipfile.ZipInfo(n);info.create_system=3;info.external_attr=0o100644<<16
                z.writestr(info,b,compress_type=0 if n.endswith(('.zip','.gz')) or '/npm-tar/' in n else 8,compresslevel=3)
        pin=digest(archive);out=dist/(('WeyAi-DE-v1.3-pilot-' if team else 'WeyAi-DE-v1.2-pilot-')+pin[:16]+'.zip')
        if not out.exists():archive.rename(out)
        if digest(out)!=pin:raise ValueError('ARCHIVE_CHANGED')
        print(pin,sha(raw),len(files))
if __name__=='__main__':build()
