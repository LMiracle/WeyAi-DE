"""Build a private, operator-pinned Linux reporter payload. Never include the CA key."""
import argparse,hashlib,importlib.util,json,os,platform,re,shutil,sys
from pathlib import Path

spec=importlib.util.spec_from_file_location('installer',Path(__file__).with_name('install.py'))
if spec is None or spec.loader is None:raise RuntimeError('trusted installer missing')
installer=importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)


def build(agent,server,ca,out,enroll=None):
    if platform.system()!='Linux' or platform.machine()!='x86_64':raise ValueError('Linux amd64 only')
    if not re.fullmatch(r'https://[a-zA-Z0-9.-]+(?::[0-9]{1,5})?',server):raise ValueError('invalid server')
    if not out.is_absolute() or out.parent.resolve(strict=True)!=out.parent:raise ValueError('unsafe output')
    parent=out.parent.stat()
    if parent.st_uid!=getattr(os,'geteuid')() or parent.st_mode&0o022:raise ValueError('private parent required')
    payload={'de-node':installer.regular(agent,128<<20),
             'de-node.service':installer.regular(Path(__file__).resolve().parents[1]/'de-node.service',65536),
             'ca.pem':installer.regular(ca,65536),'server.env':('DE_NODE_SERVER='+server+'\n').encode('ascii')}
    if enroll:
        def unique(pairs):
            if len(dict(pairs))!=len(pairs):raise ValueError('ambiguous invitation')
            return dict(pairs)
        invitation=installer.regular(enroll,65536,private=True)
        value=json.loads(invitation,object_pairs_hook=unique)
        if not isinstance(value,dict) or set(value)!={'nodeId','tenantId','token'} or not all(isinstance(v,str) for v in value.values()):raise ValueError('invalid invitation')
        if not re.fullmatch('[a-f0-9]{32}',value['nodeId']) or not re.fullmatch('[A-Za-z0-9_-]{43}',value['token']):raise ValueError('invalid invitation')
        payload['enroll.json']=invitation
    out.mkdir(mode=0o700,exist_ok=False)
    try:
        manifest=''.join(hashlib.sha256(b).hexdigest()+'  '+name+'\n' for name,b in sorted(payload.items())).encode('ascii')
        digest=hashlib.sha256(manifest).hexdigest()
        for name,data in payload.items():installer.publish(out/name,data,0o600)
        installer.publish(out/'SHA256SUMS',manifest,0o600)
        installer.verify(out,digest)
        return digest
    except BaseException:
        shutil.rmtree(out);raise


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    for name in ('agent','ca','out','enroll'):cli.add_argument('--'+name,type=Path,required=name!='enroll')
    cli.add_argument('--server',required=True)
    try:print(build(**vars(cli.parse_args())))
    except (OSError,ValueError,RuntimeError) as exc:sys.exit('bundle rejected: '+type(exc).__name__)
