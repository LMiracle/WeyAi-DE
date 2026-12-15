"""Offline T02 cache reader. No checkouts, npm, earlier evidence or env files."""
import base64, hashlib, json, shutil, subprocess as sp, sys, tarfile
from pathlib import Path as P

pin = 'c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b'
cache = P('de-im/.t02-cache').resolve()
out, lib = map(P, sys.argv[1:])
git = ['git', '-c', 'safe.directory='+str(cache/'upstream'), '--git-dir='+str(cache/'upstream/.git')]
assert sp.check_output(git+['rev-parse','v0.18.10^{commit}'],text=True).strip()==pin
# Read only selected immutable files, never copy a checkout wholesale.
allow = {'package.json','package-lock.json','tsconfig.json','server/tsconfig.json','server/run-integration-tests.mjs','docs/API.md','docs/BYOA.md','LICENSE'}
fixtures = {'_helpers.ts','computer-pairing-rotation.test.ts','runtime-server.test.ts','agent-host-placement.test.ts'}
count=0
for row in sp.check_output(git+['ls-tree','-rz',pin]).split(b'\0'):
    if not row: continue
    meta, raw = row.split(b'\t',1); name=raw.decode(); path=P(name)
    if any('.env' in part or part in {'.','..'} for part in path.parts): continue
    if name not in allow and not (name.startswith(('server/src/','shared/','agent-cli/src/')) and '/__tests__/' not in name and ('/__integration__/' not in name or path.name in fixtures)): continue
    assert meta.startswith(b'100') and not path.is_absolute()
    data=(cache/'runtime'/path).read_bytes()
    assert hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()==meta.split()[-1].decode()
    target=out/path; target.parent.mkdir(parents=True,exist_ok=True); target.write_bytes(data); count+=1
lock=(out/'package-lock.json').read_bytes()
assert hashlib.sha256(lock).hexdigest()=='fab1d7443a7b97869415b280b7c53296a52d9efeed7f7a20ea27fb8fcdef2c72'
pkgs=json.loads(lock)['packages']; wanted=set()
def add(parent,name):
    while True:
        key=(parent+'/' if parent else '')+'node_modules/'+name
        if key in pkgs: break
        assert parent
        parent=parent.rpartition('/node_modules/')[0]
    if key in wanted: return
    item=pkgs[key]
    if ('os' in item and 'linux' not in item['os']) or ('cpu' in item and 'x64' not in item['cpu']): return
    wanted.add(key)
    for dep in set(item.get('dependencies',{}))|set(item.get('optionalDependencies',{}))|{d for d in item.get('peerDependencies',{}) if not item.get('peerDependenciesMeta',{}).get(d,{}).get('optional')}: add(key,dep)
for name in '@aws-sdk/client-s3 @aws-sdk/s3-request-presigner compression dotenv drizzle-orm express fzstd ioredis lib0 openai pg tsx ws y-protocols yjs js-yaml @tiptap/y-tiptap @tiptap/pm emoji-regex'.split(): add('',name)
assert len(wanted)==246
for key in sorted(wanted):
    alg, val=pkgs[key]['integrity'].split('-',1); assert alg=='sha512'
    digest=base64.b64decode(val,validate=True).hex(); source=cache/'npm-tar'/digest
    assert hashlib.sha512(source.read_bytes()).hexdigest()==digest
    target=out/key; target.mkdir(parents=True,exist_ok=True)
    with tarfile.open(source) as archive:
        for entry in archive:
            path=P(entry.name); assert path.parts and '..' not in path.parts and not path.is_absolute()
            if len(path.parts)==1: continue
            if any('.env' in part for part in path.parts): continue
            assert entry.isfile() or entry.isdir(); entry.name='/'.join(path.parts[1:]); archive.extract(entry,target,filter='data')
for name,digest in {
    'redis-final.deb':'6e5c009ce7761d0a956dafcfcf054ddeecc7a51efcc38215f26bb5794a4e93e1',
    'redis-server_7.0.15-1ubuntu0.24.04.5_amd64.deb':'5f41607fb77674078c013b2a6196a748c3a5f6ec4bd3201cd08478dce3e26d05',
    'libjemalloc2_5.3.0-2build1_amd64.deb':'0cccf7701765b5a633b964ed551c2bd1c074cad17daea8fa20a4e9cad0adb5a8',
    'liblzf1_3.6-4_amd64.deb':'253182d4718271565d6c24125f27dd93da56fce34b34d8226615cb3553bbe73f'}.items():
    file=cache/'deb'/name; assert hashlib.sha256(file.read_bytes()).hexdigest()==digest
    sp.run(['dpkg-deb','-x',file,lib],check=True)
print(f'cache_blobs={count} npm={len(wanted)} deb=4',flush=True)
