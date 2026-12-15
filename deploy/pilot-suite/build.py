"""Frozen local plus opt-in online text mode. Only named public inputs are packaged."""
from pathlib import Path
import hashlib, json, sys, tempfile, zipfile

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path.insert(0,str(ROOT/'deploy/pilot-v1'))
from freeze import read, sha

BASE='dist/WeyAi-DE-v1.0-local-ed12b2bc72f72999.zip'
BASE_SHA='ed12b2bc72f72999647910845fb91acc5a0d662391bd6da64ed08a5cb72fdd9c'
ROLES={'dist/team-v02-A-finance-6305c35dcbabccc4.zip': '6305c35dcbabccc448e58eeef24d69e6d392ec6d362ef9c0402f7a33ce93223e', 'dist/team-v02-A-sales-a68a1d69c2bbcfe3.zip': 'a68a1d69c2bbcfe3fd153a497f7a26f8ee55bcad94d263124b916491613f5466'}
ADDITIONS=[
    "de-im/migrations/group-reply-roster-guard.sql",
    "de-im/migrations/group-roster-clock.sql",
    "de-im/migrations/team-contribution.sql",
    "de-im/patches/employee-dual-version-reply.patch",
    "de-im/patches/employee-group-candidate-basis.patch",
    "de-im/patches/employee-group-events-read.patch",
    "de-im/patches/employee-group-membership-read.patch",
    "de-im/patches/employee-group-write-scope.patch",
    "de-im/patches/employee-team-contribution.patch",
    "de-server/start-team.cmd",
    "de-server/team/company.py",
    "de-server/team/control.py",
    "de-server/team/launch.py",
    "de-server/team/member_rooms.py",
    "de-server/team/seat.py",
    "de-server/team/team_bundle.py",
    "de-server/team/trial.js",
    "dist/team-v02-A-finance-6305c35dcbabccc4.zip",
    "dist/team-v02-A-sales-a68a1d69c2bbcfe3.zip",
    "qa/validation/team-v02/team_browser.py",
    "qa/validation/team-v02/ui.mjs"
]


def file_sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def inventory():
    path=ROOT/BASE
    with path.open('rb') as source:
        if hashlib.file_digest(source,'sha256').hexdigest()!=BASE_SHA:
            raise ValueError('BASE_CHANGED')
        source.seek(0)
        with zipfile.ZipFile(source) as z:
            original=json.loads(z.read('manifest.json'))
            files={name:z.read(name) for name in original['files']}
    if any(sha(files[k])!=v for k,v in original['files'].items()):
        raise ValueError('BASE_MEMBER_CHANGED')
    for name in ADDITIONS:
        if name in files:
            raise ValueError('CONFLICTING_FILE')
        files[name]=read(name)
    if any(sha(files[k])!=v for k,v in ROLES.items()):
        raise ValueError('ROLE_CHANGED')
    files['verify.py']=read('deploy/pilot-suite/verify.py')
    files['menu.py']=read('deploy/pilot-suite/menu.py')
    files['试用操作卡.md']=read('deploy/pilot-suite/试用操作卡.md')
    sys.path.insert(0,str(ROOT/'de-server/pilot'))
    import pilot_bundle
    pilot_bundle.read_online()
    online=pilot_bundle.ONLINE_PIN
    package='dist/pilot-online-'+online['sha256'][:16]+'.zip'
    for name in ['de-server/sales/sales_model.py', 'de-server/pilot/launch.py', 'de-server/pilot/seat.py', 'de-server/pilot/pilot_model.py', 'de-server/pilot/pilot_bundle.py', 'de-server/pilot/online_model.py', 'de-server/pilot/online.js', 'demo/live_provider.py', 'qa/validation/tenant-single-console/run.py']+[package]:
        files[name]=read(name)
    if sha(files[package])!=online['sha256']:raise ValueError('ONLINE_PIN')
    if len(files)!=len({k.casefold() for k in files}):
        raise ValueError('DUPLICATE_PATH')
    manifest=dict(format='weyai-de-pilot/3',scope='online-explicit-only',base=BASE_SHA,
                  pins=dict(original['pins'],team=ROLES,online=online),modes=['sales','team','online'],
                  files={name:sha(raw) for name,raw in files.items()})
    raw=json.dumps(manifest,ensure_ascii=False,sort_keys=True,indent=2).encode()+b'\n'
    files['manifest.json']=raw
    cmd=(HERE/'Start.cmd.in').read_text(encoding='ascii')
    if cmd.count('@MANIFEST@')!=1:
        raise ValueError('MANIFEST_PLACEHOLDER')
    files['Start.cmd']=cmd.replace('@MANIFEST@',sha(raw)).replace('\n','\r\n').encode('ascii')
    return files


def build():
    files=inventory()
    with tempfile.TemporaryDirectory(dir=ROOT/'dist',prefix='suite-') as temp:
        path=Path(temp)/'local.zip'
        with zipfile.ZipFile(path,'x') as z:
            for name,data in sorted(files.items()):
                info=zipfile.ZipInfo(name)
                info.create_system=3
                info.external_attr=0o100644 << 16
                method=zipfile.ZIP_STORED if name.endswith(('.gz','.zip')) or '/npm-tar/' in name else zipfile.ZIP_DEFLATED
                z.writestr(info,data,compress_type=method,compresslevel=3)
        digest=file_sha(path)
        dest=ROOT/'dist'/('WeyAi-DE-v1.0-pilot-'+digest[:16]+'.zip')
        if dest.exists():
            if file_sha(dest)!=digest:
                raise ValueError('EXISTING_ARCHIVE_MISMATCH')
        else:
            path.rename(dest)
        return dest


if __name__=='__main__':
    print(build())
