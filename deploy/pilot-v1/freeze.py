"""Create a repeatable, local-only Windows/WSL trial, never a customer release.
The IM cache is projected from the pinned public tree, not a copy of .git.
"""
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import tempfile
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CACHE = 'de-im/.t02-cache/'
IM = 'c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b'
TREE = 'e2111fcce5752e0dae0308cbfdb4af300b2ea106cbf0d2b79d2a2a358f2dc19f'
READER = 'qa/spikes/t03-im-bridge/materialize.py'
RUNTIME = 'qa/evidence/verify13-bundle-20261208T145408Z-2b6a14/artifact/candidate.zip'
UI = 'qa/evidence/t04-weekly-ui-20261208-122824/official-ui-dist.tar.gz'
PINS = {
    'de-im/migrations/group-clock.sql': '6f8ffa0cfaf763cb32e79a119d973a8e2db87bd1e77db9b29c2afc846a4b31e7',
    'de-im/patches/employee-conditional-send.patch': '8289a148ab44bf658c6e9529cac9b7d664726bc8666b84207f49f09bce393178',
    READER: '6a56b9a9a4ea4ff7a33f1ae4739f36ab95ac626dae384eaf316cce65cbe6d9c4',
    RUNTIME: '46667ef70cb0380ed8fa4354629bfc822de5bb2773ea21a40959909bfbe9fa3b',
    UI: '200911e5faa70badd776852abb94fd024986268edf44683d46118a639b8f7c17',
    'dist/pilot-v1-ed18924df7727e7a.zip': 'ed18924df7727e7ac7a23043ef953e0f51e4b49da18d42d9f5953c87c80083b5',
    'dist/pilot-v1-e80ff45216d188a3.zip': 'e80ff45216d188a3ba48bb05553a1e9b0658a3bdcdc1e1a83f964cf342a0a7df',
}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read(name):
    path = ROOT / name
    rel = PurePosixPath(name)
    if (not rel.parts or rel.as_posix() != name or rel.is_absolute() or '..' in rel.parts
            or ':' in name or '\\' in name or '.git' in rel.parts or '.env' in name.lower()
            or path.suffix.lower() in {'.pem','.key','.pk8','.db','.sqlite','.log'}
            or path.resolve(strict=True) != path or not path.is_file()):
        raise ValueError('INVALID_PUBLIC_INPUT')
    return path.read_bytes()


def cache_files(code):
    # Preserve the exact git ls-tree bytes and the materializer's independent Git blob checks.
    tree = subprocess.check_output(['git','--git-dir='+CACHE+'upstream/.git','ls-tree','-rz',IM],cwd=ROOT)
    if sha(tree) != TREE:
        raise ValueError('CUMORA_TREE_DRIFT')
    yield CACHE+'tree.index', tree
    for row in tree.split(b'\0'):
        if not row:
            continue
        meta,name = row.split(b'\t',1)
        name = name.decode('utf8')
        if '.env' in name or not meta.startswith(b'100'):
            continue
        if name not in {'package.json','package-lock.json','tsconfig.json','server/tsconfig.json',
                        'server/run-integration-tests.mjs','docs/API.md','docs/BYOA.md','LICENSE'}:
            if not name.startswith(('server/src/','shared/','agent-cli/src/')) or '/__tests__/' in name:
                continue
            if '/__integration__/' in name and PurePosixPath(name).name not in {
                    '_helpers.ts','computer-pairing-rotation.test.ts','runtime-server.test.ts','agent-host-placement.test.ts'}:
                continue
        path = CACHE+'runtime/'+name
        data = read(path)
        if hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest() != meta.split()[-1].decode():
            raise ValueError('CUMORA_SOURCE_DRIFT')
        yield path,data
    # Only content-addressed blobs referenced by the pinned package lock are eligible.
    import base64
    packages = json.loads(read(CACHE+'runtime/package-lock.json'))['packages']
    allowed = {base64.b64decode(p['integrity'][7:],validate=True).hex() for p in packages.values()
               if p.get('integrity','').startswith('sha512-')}
    for path in sorted((ROOT/CACHE/'npm-tar').iterdir()):
        if path.name not in allowed or not re.fullmatch('[a-f0-9]{128}',path.name):
            continue
        key = CACHE+'npm-tar/'+path.name
        raw = read(key)
        if hashlib.sha512(raw).hexdigest() != path.name:
            raise ValueError('NPM_BLOB_DRIFT')
        yield key,raw
    debs = re.findall(r"'([a-zA-Z0-9_.+-]+\.deb)':'([a-f0-9]{64})'",code)
    if len(debs) != 4:
        raise ValueError('REDIS_DEPENDENCIES')
    for name,pin in debs:
        key = CACHE+'deb/'+name
        raw = read(key)
        if sha(raw) != pin:
            raise ValueError('REDIS_DRIFT')
        yield key,raw


def summary(files):
    return dict(cumora=IM,tree_index=TREE,web=sha(files[UI]),runtime=sha(files[RUNTIME]),
                bridge=sha(files['demo/live_web_inner.py']),
                employees={k:sha(files[k]) for k in PINS if k.startswith('dist/')})


def inventory():
    paths = json.loads((HERE/'files.json').read_bytes())
    files = {name:read(name) for name in paths}
    if len(files) != len(paths) or any(sha(files[k]) != v for k,v in PINS.items()):
        raise ValueError('PINNED_PROGRAM_DRIFT')
    code = files[READER].decode('utf-8')
    files.update(cache_files(code))
    # The only packaged change to this dependency: offline tree lookup, no Git metadata.
    start,end = code.index('git = ['),code.index('# Read only selected')
    insert = f"tree = (cache/'tree.index').read_bytes()\nassert pin == '{IM}' and hashlib.sha256(tree).hexdigest() == '{TREE}'\n"
    command = "sp.check_output(git+['ls-tree','-rz',pin])"
    if code.count(command) != 1:
        raise ValueError('READER_SHAPE')
    adapted = (code[:start]+insert+code[end:]).replace(command,'tree')
    compile(adapted,READER,'exec')
    files[READER] = adapted.encode()
    files['试用操作卡.md'] = files.pop('de-server/pilot/试用操作卡.md')
    files['verify.py'] = (HERE/'verify.py').read_bytes()
    manifest = dict(format='weyai-de-local/1',scope='local-only',pins=summary(files),
                    files={k:sha(v) for k,v in files.items()})
    raw = json.dumps(manifest,ensure_ascii=False,sort_keys=True,indent=2).encode()+b'\n'
    files['manifest.json'] = raw
    cmd = (HERE/'Start.cmd.in').read_text(encoding='ascii')
    files['Start.cmd'] = cmd.replace('@MANIFEST@',sha(raw)).replace('\n','\r\n').encode('ascii')
    return files


def build():
    files = inventory()
    with tempfile.TemporaryDirectory(dir=ROOT/'dist',prefix='freeze-') as temp:
        archive = Path(temp)/'local.zip'
        with zipfile.ZipFile(archive,'x') as z:
            for name,data in sorted(files.items()):
                info = zipfile.ZipInfo(name)
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                method = zipfile.ZIP_STORED if name.endswith('.gz') or '/npm-tar/' in name else zipfile.ZIP_DEFLATED
                z.writestr(info,data,compress_type=method,compresslevel=3)
        with archive.open('rb') as f:
            digest = hashlib.file_digest(f,'sha256').hexdigest()
        out = ROOT/'dist'/('WeyAi-DE-v1.0-local-'+digest[:16]+'.zip')
        if out.exists():
            with out.open('rb') as f:
                if hashlib.file_digest(f,'sha256').hexdigest() != digest:
                    raise ValueError('EXISTING_ARCHIVE_MISMATCH')
        else:
            archive.rename(out)
    return dict(path=out.relative_to(ROOT).as_posix(),sha256=digest,bytes=out.stat().st_size,
                entries=len(files),manifest=sha(files['manifest.json']),pins=summary(files))


if __name__ == '__main__':
    print(json.dumps(build(),ensure_ascii=False))
