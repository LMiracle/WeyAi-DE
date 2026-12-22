"""Publish one local linux/amd64 Docker image by ID to an operator-owned store."""
import gzip,hashlib,json,os,re,shutil,subprocess,tarfile,tempfile
from pathlib import Path


def publish(store,pin):
    if not re.fullmatch('sha256:[a-f0-9]{64}',pin):raise ValueError('IMAGE_PIN')
    store=Path(store);store.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=store) as tmp:
        raw=Path(tmp)/'source.tar';package=Path(tmp)/'image.tar.gz'
        with raw.open('xb') as out:subprocess.run(['docker','image','save',pin],stdout=out,check=True,timeout=360)
        with tarfile.open(raw,'r:') as tar:
            def read(name):
                with_file=tar.extractfile(name)
                if with_file is None:raise ValueError('IMAGE_FORMAT')
                with with_file:return with_file.read()
            rows=json.loads(read('manifest.json'));idx=json.loads(read('index.json'))['manifests']
            if len(rows)!=1 or len(idx)!=1 or rows[0].get('RepoTags') or idx[0].get('annotations'):raise ValueError('TAGGED_OR_MULTI_IMAGE')
            config=read(rows[0]['Config']);meta=json.loads(config)
            if pin not in ('sha256:'+hashlib.sha256(config).hexdigest(),idx[0]['digest']):raise ValueError('IMAGE_MISMATCH')
            if (meta['os'],meta['architecture'])!=('linux','amd64') or meta['config'].get('User')!='10001:10001':raise ValueError('IMAGE_PLATFORM')
        with raw.open('rb') as inp,package.open('xb') as out,gzip.GzipFile(filename='',mode='wb',fileobj=out,compresslevel=2,mtime=0) as dst:
            shutil.copyfileobj(inp,dst,1<<20)
        with package.open('rb') as f:digest=hashlib.file_digest(f,'sha256').hexdigest()
        size=package.stat().st_size
        if size>4<<30:raise ValueError('IMAGE_SIZE')
        index=store/'index.json';lock=store/'.publishing'
        lock.open('x').close()
        try:
            catalog=json.loads(index.read_bytes()) if index.exists() else {}
            catalog[pin]=dict(sha256=digest,size=size)
            os.replace(package,store/(digest+'.tar.gz'))
            staged=Path(tmp)/'index.json';staged.write_text(json.dumps(catalog,sort_keys=True))
            os.replace(staged,index)
        finally:
            lock.unlink()
        return catalog[pin]

if __name__=='__main__':
    import argparse
    cli=argparse.ArgumentParser(description=__doc__);cli.add_argument('store');cli.add_argument('image_id');args=cli.parse_args()
    print(json.dumps(publish(args.store,args.image_id)))
