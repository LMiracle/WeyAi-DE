import hashlib,json,subprocess,sys
from pathlib import Path

root=Path(__file__).resolve().parents[2]
def digest(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def image(tag):
    result=subprocess.run(['docker','image','inspect',tag,'--format','{{.Id}}'],capture_output=True,text=True)
    if result.returncode==0:return result.stdout.strip()
    if 'no such image' in result.stderr.lower() or 'no such object' in result.stderr.lower():return None
    raise RuntimeError('无法读取本机镜像')

def install():
    if subprocess.check_output(['docker','context','show'],text=True).strip()!='desktop-linux':raise SystemExit('仅限本机 Docker Desktop')
    meta=json.loads((root/'manifest.json').read_text())
    dsh=meta.get('flavor','standard')=='dsh'
    if dsh!=('deploy/enterprise16/dsh16.yaml' in meta['files']):raise SystemExit('DSH 配置不匹配')
    for name,sha in meta['files'].items():
        if digest(root/name)!=sha:raise SystemExit('文件校验失败：'+name)
    missing=False
    for tag,expected in meta['images'].items():
        actual=image(tag)
        if actual and actual!=expected:raise SystemExit('镜像标签冲突：'+tag)
        if not actual:missing=True
    if missing:subprocess.run(['docker','load','-i',str(root/'images.tar')],check=True)
    if not all(image(k)==v for k,v in meta['images'].items()):raise SystemExit('镜像回读失败')
    print('离线镜像校验通过',flush=True)
    return dsh

if __name__=='__main__':
    dsh=install()
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    import trial
    trial.main('--check' in sys.argv,dsh=dsh,offline=True)
