"""Isolated QA launcher. Reuse the pinned upstream IM setup; replace only participants, install and readback."""
import hashlib,os,re,sys
from pathlib import Path
assert os.getpid()==1 and re.fullmatch('[a-f0-9]{16}',sys.argv[1]) and sys.argv[2] in ('identity','joined','replay','metered')
assert os.readlink('/proc/self/ns/uts')!=sys.argv[3], 'A private UTS namespace is mandatory'
if sys.argv[2] in ('replay','metered'):assert re.fullmatch('verify13-installed-[0-9a-f]{16}',sys.argv[4]);replay=sys.argv[4]
else:replay=''
base=Path('qa/spikes/t03-im-bridge/isolated.sh').read_bytes();assert hashlib.sha256(base).hexdigest()=='e68906dc56b9f806330fd1a435c328b7e245d5b0807414602b9ee866bc8be5b0'
s=base.decode();target='M=$src/mount';assert s.count(target)==1;s=s.replace(target,'lane=$project/qa/validation/installed-dm; M=$lane/ns-$1; out=$project/qa/evidence/verify13-installed-$1; hostname A-test-linux');s=s.replace('{test,lib,home,pg,socket,admin}','{test,lib,home,pg,s,admin}').replace('pg,socket,admin','pg,s,admin').replace('$M/socket','$M/s');old='cp "$src"/{host.ts,human.mjs,device.mjs,http.mjs} "$M/test/"';assert s.count(old)==1
s=s.replace(old,r'''stage=install
origin=$project/qa/evidence/verify13-bundle-20261208T145408Z-2b6a14; dist=$project/de-client/distribution
zip=$origin/artifact/candidate.zip; reg=$origin/registration
[[ $(sha256sum "$zip" | cut -d' ' -f1) = 46667ef70cb0380ed8fa4354629bfc822de5bb2773ea21a40959909bfbe9fa3b ]]
[[ $(sha256sum "$reg/local-test-root.der" | cut -d' ' -f1) = 4a93c6b5fd0a7a56ff25e16e18600c0aa1510835539f62e64e0cd985d1b30e7b ]]
mkdir -m 755 "$M/seat"; python3 -I -B "$dist/install.py" install "$zip" "$reg/local-test-root.der" "$reg/seat.json" "$M/seat" </dev/null > "$out/install.json"
python3 -I -B "$dist/install.py" verify "$reg/local-test-root.der" "$reg/seat.json" "$M/seat" </dev/null > "$out/verify.json"
mode=$2
if [[ $mode = identity ]]; then
  mkdir "$M/seat/app"; cp "$project/de-client/employee/employee.py" "$M/seat/app/employee.py"
else
  layer=$out/layer
  if [[ $mode = joined ]]; then
    mkdir "$layer"; python3 -I -B "$dist/employee_release.py" issue "$zip" "$project/de-client/employee" "$layer" </dev/null > "$out/issue.txt"
  else
    layer=$project/qa/evidence/$3/layer
  fi
  if [[ $mode = metered ]]; then
    [[ $3 = verify13-installed-211004c2b9c85815 ]]
    [[ $(sha256sum "$layer/employee.zip" | cut -d' ' -f1) = 7b9a9d39a907e8924ddca82deb090b2c297abd2bfa4804e27eb10496572071bf ]]
    [[ $(sha256sum "$layer/root.der" | cut -d' ' -f1) = c86f3831d1059d12fe1f2ac235b9bc11d442e6a22a46dee690fe97b8d659aa7a ]]
    mount --bind /dev/null "$project/.env.test.local"; mount -o remount,bind,ro "$project/.env.test.local"
    python3 -I -B "$lane/../installed-model/reject.py" "$zip" "$layer" "$M/seat" "$dist" "$reg" </dev/null > "$out/rejections.json"
  fi
  python3 -I -B "$dist/employee_release.py" install "$zip" "$layer/employee.zip" "$layer/root.der" "$M/seat" </dev/null > "$out/layer-install.txt"
  mode=joined
fi
# Seat is inside private tmpfs. Make the verified files readable but non-writable by the worker uid.
chmod -R a+rX,go-w "$M/seat"; chmod a+rx "$M/seat/active/deepseek-harness-sdk-runtime-linux-x64"
printf '%s' "$mode" > "$M/mode"; cp "$src"/{host.ts,http.mjs} "$lane/human.mjs" "$M/test/"
if [[ $2 = metered ]]; then python3 -I -B "$lane/../installed-model/stage.py" "$lane/human.mjs" "$M/test" </dev/null; fi
printf '@installed\n' >&3''');start=s.index('if [[ $rc = 23 ]]');end=s.index('stage=teardown;',start);s=s[:start]+'[[ $rc = 0 ]]; stage=sql; cd "$project"; python3 -I -B "$lane/readback.py" "$M" "$1" </dev/null >&3\n'+s[end:]+'\nprintf "@clean_exit\\n" >&3\n';os.execv('/bin/bash',['/bin/bash','--noprofile','--norc','-c',s,'installed',sys.argv[1],sys.argv[2],replay])
