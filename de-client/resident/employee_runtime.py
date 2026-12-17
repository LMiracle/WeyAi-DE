"""Per-seat WSL runtime. Only fixed provisioning scripts run outside bwrap."""
import base64,json,re,subprocess
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
KIT=ROOT/'dist/runtime-kit'
WSL=['wsl.exe','-d','Ubuntu-22.04','-u','root','--cd',str(ROOT),'--exec']
PREFIX=r'''set -euo pipefail
umask 077
base=/var/lib/weyai-runtime
target=$base/$1
[[ $1 =~ ^[a-f0-9]{16}$ && $2 =~ ^[a-f0-9]{64}$ ]]
if [[ ! -e $base ]];then mkdir -m700 "$base";fi
[[ $(realpath -e "$base") = "$base" && $(stat -c %u:%g:%a "$base") = 0:0:700 && ! -L $target ]]
'''
BOUND=r'''[[ -d $target && $(stat -c %u:%g:%a "$target") = 0:0:700 && $(<"$target/.owner") = "$1:$2" ]]
'''
INSTALL=r'''[[ $(uname -m) = x86_64 ]]
for n in bwrap prlimit timeout tar sha256sum; do command -v "$n" >/dev/null; done
if [[ ! -d $target ]]; then
 stage=$(mktemp -d "$base/.install-XXXXXXXX"); trap 'rm -rf -- "$stage"' EXIT
 cp dist/runtime-kit/linux.tar.gz "$stage/archive"
 echo "$2  $stage/archive" | sha256sum --check --status
 mkdir "$stage/kit" "$stage/site"
 tar --no-same-owner -xzf "$stage/archive" -C "$stage/kit"
 rm "$stage/archive"
 chmod -R a+rX "$stage/kit" "$stage/site"
 (cd "$stage/kit"; find . -type f -print0 | sort -z | xargs -0 sha256sum > ../files.sha)
 echo "$1:$2" > "$stage/.owner"
 mv -T "$stage" "$target"
fi
''' + BOUND + r'''(cd "$target/kit"; sha256sum --quiet -c ../files.sha)
'''
SANDBOX=r'''args=(--unshare-all --unshare-user --disable-userns --die-with-parent --new-session --uid 65534 --gid 65534 --cap-drop ALL --ro-bind /usr/bin /usr/bin --ro-bind /usr/lib /usr/lib --ro-bind /usr/lib64 /usr/lib64 --ro-bind "$target/kit" /rt --ro-bind "$target/kit/bin/mawk" /etc/alternatives/awk --symlink usr/bin /bin --symlink usr/lib /lib --symlink usr/lib64 /lib64 --dev /dev --size 67108864 --tmpfs /tmp --size 33554432 --tmpfs /work --chdir /work --clearenv --setenv PATH /rt/bin:/usr/bin --setenv HOME /work --setenv LANG C.UTF-8 --setenv PYTHONDONTWRITEBYTECODE 1)
'''
RUN=BOUND+SANDBOX+r'''exec timeout -k 1 12 bwrap "${args[@]}" --ro-bind "$target/site" /site --setenv PYTHONPATH /site -- /usr/bin/prlimit --nproc=48 --as=536870912 --fsize=8388608 --cpu=7 -- /rt/bin/python3 -IB -c "$3"'''
PIP=BOUND+SANDBOX+r'''stage=$(mktemp -d "$target/.pip-XXXXXXXX"); trap 'rm -rf -- "$stage"' EXIT
chmod 700 "$stage"
timeout -k 1 22 bwrap "${args[@]}" --bind "$stage" /install --setenv PYTHONPATH /rt/pip.zip -- /rt/bin/python3 -m pip --isolated install -q --no-cache-dir --disable-pip-version-check --no-index --only-binary=:all: --find-links=/rt/wheels --target=/install --no-compile "$3"
[[ -z $(find "$stage" ! -type f ! -type d -print -quit) ]]
chmod -R a+rX "$stage"
cp -an "$stage/." "$target/site/"
'''
MODULES={'openpyxl':'openpyxl','docx':'python-docx','packaging':'packaging','lxml':'lxml','et_xmlfile':'et-xmlfile','typing_extensions':'typing-extensions'}

class Runtime:
    def __init__(self,nonce):
        if not re.fullmatch('[a-f0-9]{16}',nonce):raise ValueError('RUNTIME_ID')
        self.nonce=nonce
        self.path='/var/lib/weyai-runtime/'+nonce
        self.pin=(KIT/'linux.sha256').read_text(encoding='ascii').strip()
        if not re.fullmatch('[a-f0-9]{64}',self.pin):raise ValueError('RUNTIME_PIN')

    def call(self,code,arg='',data=b''):
        p=subprocess.run([*WSL,'/bin/bash','-c',PREFIX+code,'runtime',self.nonce,self.pin,arg],input=data,capture_output=True,timeout=50)
        if p.returncode:raise ValueError('RUNTIME_INSTALL' if code==INSTALL else 'RUNTIME_FAILED')
        return p.stdout

    def exists(self):return self.call('if [[ -d $target ]]; then printf yes; fi')==b'yes'

    def ensure(self):
        self.call(INSTALL)
        rc,log,_=self.run('test "$(command -v python3)" = /rt/bin/python3; python3 -V; bash --version | head -1; node --version; python3 -c "import sqlite3, ssl; import sys; assert sys.prefix==\\\"/rt\\\""',{},False)
        if rc or 'Python 3.12' not in log or 'v24.' not in log:raise ValueError('RUNTIME_SELFTEST')
        return log.strip()

    def run(self,script,files,repair=True):
        from machine import GUEST
        payload=json.dumps(dict(files=files,script=script)).encode()
        guest=GUEST.replace("'/bin/bash'","'/rt/bin/bash'")
        result=json.loads(self.call(RUN,guest,payload))
        if repair and result[0]:
            missing=re.search(r"ModuleNotFoundError: No module named '([a-z_]+)'",result[1])
            if missing and missing[1] in MODULES:
                self.call(PIP,MODULES[missing[1]])
                return self.run(script,files,False)
        return result

    def remove_if_present(self):
        if self.exists():self.remove()

    def remove(self):
        self.call(BOUND+'rm -rf --one-file-system -- "$target"; test ! -e "$target"')
