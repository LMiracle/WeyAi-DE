"""Build offline x64 payloads from the approved build machine, not the target."""
import io,sys,shutil,zipfile,subprocess,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'dist/runtime-kit'
WHEELS={
'7a91720bc756843502c3b7504c77b8fe44217c85c537d85037f0f536151b2caa',
'0871dd64bfd2e230a8ed6d05edcd94add024f8449f973a19dfec53708917ffc8',
'5282c12b107bffeef825f4617dc029afaf41d0ea60823bbb665ef3079dc79de2',
'09abb1bccd265c01f4a3aa3f7a7db064b36514d2cba19a2f694fe6150451a759',
'08c20d6058916fb19853fcf080f7f42b6270d89eac9fa5f8c15f691c0017fabe',
'481caa481374e813c1b176ada14e97f1f67a4539ce9cfeb3f350d78d6370c2e8'}

def windows():
    base=Path(sys.base_prefix)
    assert sys.version_info[:2]==(3,11)
    for n in ('python.exe','python3.dll','python311.dll','vcruntime140.dll','vcruntime140_1.dll','LICENSE.txt'):
        yield n,(base/n).read_bytes()
    for p in (base/'DLLs').iterdir():
        if p.suffix in ('.dll','.pyd') and not p.name.startswith(('tcl','tk','_tk','_test')):yield p.name,p.read_bytes()
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,'w',zipfile.ZIP_DEFLATED) as z:
        for p in sorted((base/'Lib').rglob('*.py')):
            rel=p.relative_to(base/'Lib')
            if rel.parts[0] not in ('site-packages','test','idlelib','tkinter','ensurepip','venv','turtledemo','distutils') and p.name not in ('sitecustomize.py','usercustomize.py'):
                z.write(p,rel.as_posix())
    yield 'python311.zip',buf.getvalue()
    yield 'python311._pth',b'python311.zip\n.\n'
    node=Path(shutil.which('node')).parent
    for n in ('node.exe','LICENSE'):yield n,(node/n).read_bytes()


def build():
    OUT.mkdir(exist_ok=True)
    wh=ROOT/'dist/runtime-wheels'
    assert {hashlib.sha256(p.read_bytes()).hexdigest() for p in wh.iterdir()}==WHEELS and len(list(wh.iterdir()))==len(WHEELS)
    shell=r'''set -euo pipefail
work=$(mktemp -d); trap 'rm -rf -- "$work"' EXIT
mkdir -p "$work"/{bin,lib,licenses,wheels}
cp /usr/bin/{python3.12,bash,mawk} "$work/bin/"
ln -s python3.12 "$work/bin/python3"; ln -s python3 "$work/bin/python"
cp -a /usr/lib/python3.12 "$work/lib/"
rm -f "$work/lib/python3.12/sitecustomize.py"
mkdir -p "$work/lib/python3/dist-packages"
cp -a /usr/lib/python3/dist-packages/{cryptography,_cffi_backend*.so} "$work/lib/python3/dist-packages/"
cp /usr/share/python-wheels/pip-24.0-py3-none-any.whl "$work/pip.zip"
cp dist/runtime-wheels/*.whl "$work/wheels/"
cp /root/.nvm/versions/node/v24.14.1/bin/node "$work/bin/"
cp /root/.nvm/versions/node/v24.14.1/LICENSE "$work/licenses/node"
for n in python3.12 bash python3-pip mawk python3-cryptography python3-cffi-backend; do cp /usr/share/doc/$n/copyright "$work/licenses/$n"; done
cd "$work"
tar --sort=name --mtime=@0 --owner=0 --group=0 --exclude=__pycache__ --exclude='config-3.12-*' -czf - bin lib licenses wheels pip.zip'''
    with (OUT/'linux.tar.gz').open('wb') as f:
        subprocess.run(['wsl.exe','-d','Ubuntu-22.04','-u','root','--cd',str(ROOT),'--exec','/bin/bash','-c',shell],stdout=f,check=True)
    pin=hashlib.sha256((OUT/'linux.tar.gz').read_bytes()).hexdigest()
    (OUT/'linux.sha256').write_text(pin,encoding='ascii')
    print(pin)

if __name__=='__main__':build()
