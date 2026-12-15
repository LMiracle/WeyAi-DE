"""No valid runtime is fabricated: these fixtures must NEVER install or execute."""
import hashlib, json, os, sqlite3, subprocess, sys, tempfile, zipfile
from pathlib import Path

EXE='deepseek-harness-sdk-runtime-linux-x64'
SO='immutable-native/node-addon-require-builtin-linux-x64-gnu/0.1.10/linux-x64-gnu/linux-x64-gnu-napi-v9.node'
SYSTEM='dfa6d5861f51ddb5112a7c92e560752d79c2a89362c0634c8d4f0fc888b21487'
ADDON='pkg/'+SYSTEM+'/@deepseek-ai/node-addon-system-linux-x64/bin/glibc/system.node'
PINS={EXE:'ad35d8d764002adb6812cfb5e97aa55abf887ada0ea7ca9156ff1cbb2d1ed7a8',SO:'23048ee9bb5ee3bc20bce334b2fc7d3b5ad9c6b17028d0d40c2c54e199f0b826',ADDON:SYSTEM}
TARGET=dict(tenant='A',employee='A-sales',host='A-test-linux',instance='inst-sales-01',im='fixture-im-sales')
APPROVAL='8618de931094eb42c11843bdc2aac1975e06674b43a38b6444a84051b0110c34'

def enc(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()
def base():
    with sqlite3.connect('file:/approved.sqlite?mode=ro&immutable=1',uri=True) as db:
        [(snapshot,ap)] = db.execute('select snapshot,digest from approved').fetchall()
    assert ap==APPROVAL
    return dict(format='de-linux-dsh-test/1',target=TARGET,config=json.loads(snapshot),config_revision=2,config_approval=ap,files=PINS)

def command(*args):return subprocess.run(args,capture_output=True,timeout=12,check=True).stdout

def main():
    os.umask(0o077); p=Path('/tmp/negative'); p.mkdir(); install=Path('/installer.py')
    assert install.is_file(), 'ENTRYPOINT_MISSING: no pinned runtime installer'
    for key in ('good','wrong'):
        command('openssl','genpkey','-algorithm','Ed25519','-out',str(p/key)); (p/(key+'.der')).write_bytes(command('openssl','pkey','-in',str(p/key),'-pubout','-outform','DER'))
    cases=[('extra-member','MEMBERS'),('wrong-root','SIGNATURE'),('manifest-edit','SIGNATURE')]+[('wrong-'+k,'BINDING') for k in TARGET]+[('approval','CONFIG_APPROVAL'),('repinned','PINS'),('payload-byte','PAYLOAD')]
    for case,reason in cases:
        m=base(); expect=dict(TARGET); root=p/'good.der'; file=p/'candidate'; unsigned=enc(m)
        if case.startswith('wrong-') and case!='wrong-root':expect[case[6:]]='different'
        if case=='wrong-root':root=p/'wrong.der'
        if case=='approval': m['config']['rules']+='!'
        if case=='repinned': m['files']=dict(PINS);m['files'][EXE]=hashlib.sha256(b'not-runtime').hexdigest()
        signed=enc(m); (p/'msg').write_bytes(signed)
        sig=command('openssl','pkeyutl','-sign','-rawin','-inkey',str(p/'good'),'-in',str(p/'msg'))
        if case=='manifest-edit':m['config']['rules']+='changed after signature'
        with zipfile.ZipFile(file,'w') as z:
            z.writestr('manifest.json',enc(m));z.writestr('manifest.sig',sig)
            for f in PINS:z.writestr(f,b'not-runtime')
            if case=='extra-member':z.writestr('unexpected.txt',b'must not be copied')
        (p/'registration').write_bytes(enc(expect)); dest=p/'seat'; dest.mkdir(exist_ok=True)
        r=subprocess.run([sys.executable,'-I','-B',str(install),'install',str(file),str(root),str(p/'registration'),str(dest)],capture_output=True,timeout=12)
        assert r.returncode==2 and json.loads(r.stdout)=={'error':reason} and list(dest.iterdir())==[], (case,r.returncode,r.stdout,r.stderr,list(dest.iterdir()))
        print(json.dumps(dict(case=case,exit=r.returncode,error=reason,published_files=0)),flush=True)
    return 0

if __name__=='__main__':sys.exit(main())
