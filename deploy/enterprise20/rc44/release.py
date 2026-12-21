"""Prepare an immutable offline deployment input from a verified execution host."""
import argparse,hashlib,json,ipaddress,shutil,subprocess,re
from pathlib import Path


def digest(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    return h.hexdigest()


def main():
    p=argparse.ArgumentParser();p.add_argument('out',type=Path);p.add_argument('--control',required=True,type=ipaddress.IPv4Address)
    p.add_argument('--node',type=Path,required=True);p.add_argument('--cert-dir',type=Path,required=True)
    for k in ['server','worker']:p.add_argument('--'+k,required=True)
    args=p.parse_args();src=Path(__file__).resolve().parent;out=args.out;out.mkdir(mode=0o700,parents=True,exist_ok=False)
    manifest={'control':str(args.control)}
    for k in ['server','worker']:
        pin=getattr(args,k)
        if not re.fullmatch('sha256:[0-9a-f]{64}',pin):raise ValueError('image ID required')
        actual=subprocess.check_output(['docker','image','inspect','-f','{{.Id}} {{.Os}}/{{.Architecture}}',pin],text=True).strip()
        if actual!=pin+' linux/amd64':raise ValueError('platform mismatch')
        manifest[k]=pin
        import gzip
        with subprocess.Popen(['docker','save',pin],stdout=subprocess.PIPE) as proc,gzip.open(out/(k+'.tar.gz'),'wb',compresslevel=3) as f:
            assert proc.stdout is not None
            shutil.copyfileobj(proc.stdout,f);proc.stdout.close()
            if proc.wait():raise ValueError('save failed')
    (out/'release.json').write_text(json.dumps(manifest))
    for k in ('control','edge'):
        cert=args.cert_dir/k/'ca';subprocess.run(['openssl','x509','-in',str(cert),'-noout','-checkend','86400'],check=True)
        if b'PRIVATE KEY' in cert.read_bytes():raise ValueError('not a public certificate')
        shutil.copyfile(cert,out/(k+'.crt'))
    shutil.copyfile(args.node,out/'de-node');shutil.copyfile(src.parent/'rc41'/'relay.py',out/'relay.py')
    template=(src.parent/'rc41'/'node.yaml').read_text()
    template=re.sub('image: sha256:[0-9a-f]{64}', 'image: '+args.server,template)
    template=template.replace('      WSL_DISTRO_NAME:', '      DE_HOST_NAME: ${DE_HOST_NAME}\n      DE_HOST_OS: ${DE_HOST_OS}\n      DE_HOST_IP: ${DE_HOST_IP}\n      WSL_DISTRO_NAME:')
    (out/'compose.yaml').write_bytes(template.encode())
    checks={f.name:digest(f) for f in out.iterdir()};sums=out/'SHA256SUMS'
    sums.write_bytes(''.join(f'{v}  {k}\n' for k,v in checks.items()).encode());checks[sums.name]=digest(sums)
    for name in ['activate.sh','prepare.sh']:(out/name).write_bytes((src/name).read_text().encode())
    (out/'sha256.json').write_text(json.dumps(checks));print('release validated',len(checks))

if __name__=='__main__':main()
