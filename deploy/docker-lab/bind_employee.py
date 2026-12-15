"""Local-only pairing handoff. Never print, persist on the host, or put device secrets in argv/env."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
import zipfile

sys.path.insert(0,str(Path(__file__).resolve().parent))
from lab_resources import ALPINE, ROOT, VOLUMES, require, run, service, volumes

RUNTIME='qa/evidence/verify13-bundle-20261208T145408Z-2b6a14/artifact/candidate.zip'
EMPLOYEE='qa/evidence/verify13-installed-211004c2b9c85815/layer/employee.zip'
PINS={'active': '46667ef70cb0380ed8fa4354629bfc822de5bb2773ea21a40959909bfbe9fa3b',
      'app': '7b9a9d39a907e8924ddca82deb090b2c297abd2bfa4804e27eb10496572071bf'}
BASE=['run','--rm','--pull=never','--label','com.weyai.de.lab=weyai-de-lab-r1','--network','none','--read-only','--cap-drop','ALL','--security-opt','no-new-privileges:true','--pids-limit','32','--memory','64m','--ulimit','core=0:0','--log-driver','none']
ENROLL=r'''set -eu
umask 077
cd /bootframe
[ -d . ] && [ ! -L boot.json ]
if [ -f boot.json ]; then
 [ "$(stat -c '%a:%u:%g' boot.json)" = 600:0:0 ]
 cmp -s - boot.json || { printf '%s\n' DIFFERENT_BINDING >&2; exit 5; }
 printf 'EXISTING\n'
else
 temp=$(mktemp .enroll.XXXXXX)
 trap 'rm -f "$temp"' EXIT HUP INT TERM
 cat > "$temp"
 ln "$temp" boot.json
 printf 'BOUND\n'
fi'''


def checked_approved_tree(release):
    require(isinstance(release,str) and re.fullmatch('[a-f0-9]{64}',release),'BAD_APPROVAL')
    volumes(False)
    mount='type=volume,source='+VOLUMES['release']+',target=/v,readonly,volume-nocopy'
    def read_mount(cmd): return run(BASE+['--user','65534:65534','--mount',mount,'--entrypoint','/bin/busybox',ALPINE,*cmd],timeout=75)
    raw=read_mount(['cat','/v/current/release.json']);require(hashlib.sha256(raw).hexdigest()==release,'RELEASE_IS_NOT_THE_SERVER_APPROVAL')
    body=json.loads(raw);require(body.get('format')=='de-release/1' and body.get('target',{}).get('tenant')=='A' and body['target'].get('employee')=='A-sales','TARGET')
    verified={};owner=None
    for prefix,rel,k in [('active',RUNTIME,'runtime'),('app',EMPLOYEE,'employee')]:
        p=ROOT/rel
        with p.open('rb') as f: h=hashlib.file_digest(f,'sha256').hexdigest()
        require(h==body[k+'_sha256']==PINS[prefix],'ARCHIVE_CHANGED')
        with zipfile.ZipFile(p) as z:
            manifest=z.read('manifest.json'); m=json.loads(manifest)
            require(m['target']==body['target'] and m['files']==body[k+'_files'] and hashlib.sha256(manifest).hexdigest()==body[k+'_manifest'],'APPROVAL_MANIFEST')
            if prefix=='active': owner=m['config']['owner']
            for path in z.namelist():
                require(path and '..' not in path and not path.startswith('/') and re.fullmatch(r'[A-Za-z0-9/@._-]+',path),'ARCHIVE_PATH')
                with z.open(path) as f: verified['/v/current/'+prefix+'/'+path]=hashlib.file_digest(f,'sha256').hexdigest()
    hashes=read_mount(['sha256sum',*verified]).decode().splitlines(); actual={v.split('  ',1)[1]:v.split('  ',1)[0] for v in hashes};require(actual==verified,'DEPLOYED_TREE_DRIFT');require(owner=='A-backup','UNEXPECTED_OWNER')
    return dict(release=release,owner=owner,target=body['target'],cli_version=body['cli_version'],hashes=actual)


def pair_to_volume(release):
    tree=checked_approved_tree(release)
    im=service('im');wire=run(['exec',im,'/lab/im-client','pair'],timeout=35)
    require(0<len(wire)<4096,'PAIR_RECEIPT'); pair=json.loads(wire); require(isinstance(pair,dict) and set(pair)=={'computer','device_token'},'PAIR_FORMAT')
    dev=pair['computer'];require(isinstance(dev,str) and re.fullmatch(r'comp-[a-z0-9-]{1,80}',dev) and type(pair['device_token']) is str and 0<len(pair['device_token'])<=2048,'PAIR_SCOPE')
    frame=dict(release=release,computer=dev,device_token=pair['device_token'],im_base='http://127.0.0.1:18443',model_base='http://127.0.0.1:18444/v1')
    payload=(json.dumps(frame,separators=(',',':'))+'\n').encode(); m='type=volume,source='+VOLUMES['boot']+',target=/bootframe,volume-nocopy'
    ack=run(BASE+['-i','--mount',m,'--entrypoint','/bin/sh',ALPINE,'-c',ENROLL],data=payload).decode().strip();require(ack in ('BOUND','EXISTING'),'BIND_RECEIPT')
    verify='test ! -L /bootframe/boot.json && test "$(stat -c %a:%u:%g /bootframe/boot.json)" = 600:0:0 && cmp -s - /bootframe/boot.json'
    run(BASE+['-i','--mount',m+',readonly','--entrypoint','/bin/sh',ALPINE,'-c',verify],data=payload)
    return {**tree,'computer':dev,'enrollment':ack}


if __name__=='__main__':
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('action',choices=('verify-release','bind'));a.add_argument('release',help='approved digest returned by DE-Server');opts=a.parse_args();print(json.dumps((pair_to_volume if opts.action=='bind' else checked_approved_tree)(opts.release),sort_keys=True))
