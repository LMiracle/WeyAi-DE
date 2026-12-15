"""Local QA only. Build from the three fixed D-project mirror paths or cold-consume an existing candidate."""
import argparse, hashlib, json, re, sys, tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from sandbox import HERE,ROOT,PRODUCT,DB,new_run,sandbox,dump
sys.path.insert(0,str(PRODUCT))
from install import EXE,SO,ADDON,PINS,SYSTEM

MIRROR=HERE/'input'
REL=[Path('m0-linux-runtime-20261208-010324/dist')/EXE,Path('m0-linux-runtime-20261208-010324/dist')/SO,Path('wey-de-sdk-system-aa3')/ADDON.removeprefix('pkg/')]
T=dict(tenant='A',employee='A-sales',host='A-test-linux',instance='inst-sales-01',im='fixture-im-sales')

def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--replay',metavar='LOCAL_EVIDENCE_DIR',type=Path);a=parser.parse_args()
    out=new_run(); print(out,flush=True); summary={'status':'NOT_RUN','runtime':'NOT_RUN','sdk':'NOT_RUN','im':'NOT_RUN','inference':'NOT_RUN'}
    try:
        product=PRODUCT/'install.py'; static=[(product,'/trusted/install.py',False)]
        if not a.replay:
            expected=[MIRROR/r for r in REL]; missing=[p.relative_to(ROOT).as_posix() for p in expected if not p.is_file()]
            if missing:
                summary.update(status='BLOCKED_INPUT',missing=missing,source_base_as_specified='%LOCALAPPDATA%/hermes/cache/scratch',opened_original_source=False)
                print('BLOCKED_INPUT: three fixed project-local source files required, no lookup outside project');return 3
            if any(MIRROR.resolve() not in p.resolve().parents or ROOT not in p.resolve().parents for p in expected): raise ValueError('SOURCE_OUTSIDE_PROJECT')
            for p,pin in zip(expected,(PINS[EXE],PINS[SO],SYSTEM)):
                if sha(p)!=pin: raise ValueError('SOURCE_PIN')
            origin=out; materials=out/'artifact'; materials.mkdir()
            rc=sandbox(out,'issue',static+[(DB,'/approval.sqlite',False),(HERE/'issue.py','/issue.py',False),(materials,'/out',True)]+[(p,'/inputs/'+n,False) for p,n in zip(expected,('exe','native','system'))],['/issue.py'])
            if rc:return rc
            pub=json.loads((out/'issue.stdout').read_bytes());der=bytes.fromhex(pub['test_public_der']);assert hashlib.sha256(der).hexdigest()==pub['root_sha256']
            roots=out/'registration';roots.mkdir();(roots/'local-test-root.der').write_bytes(der);dump(roots/'seat.json',T)
        else:
            origin=a.replay.resolve(strict=True)
            if origin.parent!=ROOT/'qa/evidence' or not re.fullmatch(r'verify13-bundle-[0-9]{8}T[0-9]{6}Z-[a-f0-9]{6}',origin.name): raise ValueError('REPLAY_SCOPE')
        z=origin/'artifact/candidate.zip';pub=origin/'registration/local-test-root.der';seat=origin/'registration/seat.json'
        for p in (z,pub,seat):
            if origin not in p.resolve(strict=True).parents:raise ValueError('REPLAY_SCOPE')
        summary.update(package=str(z.relative_to(ROOT)),package_sha256=sha(z),public_key_sha256=sha(pub))
        reg=[(pub,'/root.der',False),(seat,'/registration.json',False)]
        with tempfile.TemporaryDirectory(dir=out,prefix='seat-') as tmp:
            d=Path(tmp);rc=sandbox(out,'install',static+reg+[(z,'/candidate.zip',False),(d,'/seat',True)],['/trusted/install.py','install','/candidate.zip','/root.der','/registration.json','/seat'])
            if rc:return rc
            assert all(sha(d/'active'/n)==pin for n,pin in PINS.items()); summary.update(installed=True)
            rc=sandbox(out,'cold',static+reg+[(d,'/seat',False),(HERE/'cold.py','/cold.py',False)],['/cold.py'])
            if rc:return rc
            probe=json.loads((out/'cold.stdout').read_bytes());assert probe['installed_sha256']==PINS and probe['sdk_exit']==0 and probe['cli_version']=='0.2.3-alpha.3' and probe['manifest_sha256']==sha(d/'active/manifest.json')
            summary.update(status='PASS_TECHNICAL_ONLY',runtime=probe['cli_version'],sdk=probe['initialize']['result'],manifest_sha256=probe['manifest_sha256']);print(summary['status']);return 0
    finally:dump(out/'receipt.json',summary)

if __name__=='__main__':sys.exit(main())
