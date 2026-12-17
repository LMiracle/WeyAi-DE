import sys,os,tempfile,subprocess as sp
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent));import live_package as pkg
import json,secrets,re
pin=sys.argv[1];manifest=sys.argv[2]
evidence=Path('qa/validation/resident-pilot/evidence')/secrets.token_hex(8);evidence.mkdir()
script=Path('qa/validation/resident-pilot/runtime_child.py').resolve()
with tempfile.TemporaryDirectory(dir=pkg.ROOT/'dist') as tmp:
 d=Path(tmp)/'trial';pkg.extract(pin,d);folder=d/'.de-local/resident'
 exe=d/'runtime/windows/python.exe';env=dict(os.environ,PATH=str(exe.parent)+';'+os.environ['SystemRoot']+'/System32')
 code="import sys,runpy;sys.path.insert(0,'de-server/resident');import start;assert start.ROOT==__import__('pathlib').Path.cwd();sys.argv=sys.argv[1:];runpy.run_path(sys.argv[0],run_name='__main__')"
 try:
  for phase in ('first','recover','retired'):
   sp.run([exe,'-IB','verify.py',manifest],cwd=d,env=env,check=True)
   sp.run([exe,'-IB','-X','utf8','-c',code,str(script),str(folder),phase],cwd=d,env=env,check=True,timeout=145)
   if phase!='retired':(folder/(phase+'.json')).rename(evidence/(phase+'.json'))
  a,b=[json.loads((evidence/(n+'.json')).read_bytes()) for n in ('first','recover')]
  assert a['pid']!=b['pid'] and a['history']==b['history'][:2] and len(b['history'])==4 and all(a[k]==b[k] for k in ('lease','device','room','nonce'))
  assert not (folder/'employee').exists()
  (evidence/'result.json').write_text(json.dumps(dict(pin=pin,manifest=manifest,nonce=a['nonce'],dependency='openpyxl 3.1.5',retired=True)))
  print('PASS',evidence.name,a['nonce'])
 finally:
  if (folder/'instance').exists():
   nonce=(folder/'instance').read_text();assert re.fullmatch('[a-f0-9]{16}',nonce);print('qa_nonce',nonce)
   sp.run(['wsl.exe','-d','Ubuntu-22.04','-u','root','--exec','/usr/bin/python3','-IB','-c',"from pathlib import Path;import shutil,sys;p=Path('/var/lib/weyai-resident')/sys.argv[1];assert p.resolve()==p and not (p/'im/pg/postmaster.pid').exists();shutil.rmtree(p) if p.exists() else None;assert not p.exists()",nonce],check=True)
