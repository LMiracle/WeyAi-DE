"""Cold offline probe; supply verified wheel and native archive. No task/model request."""
import argparse, hashlib, json, os, pathlib, queue, shutil, subprocess as sub, tarfile, tempfile, threading, time, zipfile
from pathlib import Path
WHEEL='bc8c96614ea930489024f8fe2a4a7e0119940a5428bfafd00fc1bc7a3b373043'
TAR='37d379fcd755257955e4986d630fc2873f5bf3e5fe1b0ba2182b59caa5ed200d'
BINDING='23048ee9bb5ee3bc20bce334b2fc7d3b5ad9c6b17028d0d40c2c54e199f0b826'
IMAGE='sha256:6c55ddbef96911f9f36d1330ffe3f7557c019d49434e738cafabd1a3dd6b4bac'
N='node-addon-require-builtin-linux-x64-gnu'; SO='linux-x64-gnu-napi-v9.node'; EXE='deepseek-harness-sdk-runtime-linux-x64'
def digest(p):
 with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def copy(f,d):
 d.parent.mkdir(parents=True,exist_ok=True)
 with d.open('xb') as w:shutil.copyfileobj(f,w)
def main():
 ap=argparse.ArgumentParser();ap.add_argument('wheel',type=Path);ap.add_argument('native_tgz',type=Path);ap.add_argument('scratch',type=Path);a=ap.parse_args()
 if digest(a.wheel)!=WHEEL or digest(a.native_tgz)!=TAR:raise SystemExit('artifact mismatch, not executed')
 with tempfile.TemporaryDirectory(dir=a.scratch,prefix='readonly-runtime-') as d:
  root=Path(d);cache=root/'immutable-native';so=cache/N/'0.1.10/linux-x64-gnu'/SO
  with zipfile.ZipFile(a.wheel) as w:
   for rel in [EXE,EXE+'-rg','linux-x64/downloads.json']:
    with w.open('deepseek_harness_runtime/runtime/'+rel) as f:copy(f,root/rel)
  for rel in [EXE,EXE+'-rg']:(root/rel).chmod(0o755)
  with tarfile.open(a.native_tgz) as t, t.extractfile('package/prebuilt/'+SO) as f:copy(f,so)
  if digest(so)!=BINDING:raise SystemExit('binding mismatch')
  flags=['docker','run','--rm','--pull=never','--network','none','--user','65534:65534','--cap-drop','ALL','--security-opt','no-new-privileges','--read-only','--pids-limit','96','--memory','768m','--tmpfs','/tmp:rw,nosuid,nodev,noexec,size=256m','--env','HOME=/tmp/home','--env','DSH_HOME=/tmp/dsh','--mount','type=bind,src='+root.resolve().as_posix()+',dst=/dist,readonly','--entrypoint','/bin/sh']
  opts=[IMAGE,'-c','set -eu; umask 077; mkdir -p "$HOME" "$DSH_HOME"; cd "$HOME"; exec timeout 30 "$@"','de-probe'];run='/dist/'+EXE
  fixed=['--env','NARB_NATIVE_CACHE_DIR=/dist/immutable-native'];obs={}
  def single(key,options,args):
   p=sub.run(flags+options+opts+args,capture_output=True,timeout=45);o=p.stdout.decode(errors='replace');e=p.stderr.decode(errors='replace');obs[key]={'exit':p.returncode,'stdoutHead':o.splitlines()[:2],'stderrHead':e.splitlines()[:1]};return p.returncode,o,e
  rc,v,_=single('version',[],[run,'--version']);assert rc==0 and v.strip()=='0.2.3-alpha.3'
  rc,o,_=single('composition',[],[run,'--profile','headless','--dump-config']);assert rc==0 and '@deepseek-ai/dsh-headless' in o
  rc,_,e=single('nativeUnstaged',[],[run,'headless','--help']);assert rc!=0 and 'No usable native binding found for '+N in e
  rc,o,_=single('nativeReadonly',fixed,[run,'headless','--help']);assert rc==0 and 'Usage: dsh --profile headless' in o
  p=sub.Popen(flags+['-i']+fixed+opts+[run,'--profile','sdk-minimal'],stdin=sub.PIPE,stdout=sub.PIPE,stderr=sub.PIPE,text=True,encoding='utf-8',errors='replace');q=queue.Queue();stderr=[]
  def frames():
   for line in p.stdout:
    try:q.put(json.loads(line))
    except ValueError:pass
   q.put(None)
  def err():
   for line in p.stderr:stderr.append(line[:500])
  th=threading.Thread(target=frames,daemon=True);te=threading.Thread(target=err,daemon=True);th.start();te.start()
  def rpc(i,method,params):
   p.stdin.write(json.dumps({'jsonrpc':'2.0','id':i,'method':method,'params':params})+'\n');p.stdin.flush();end=time.monotonic()+22
   while time.monotonic()<end:
    frame=q.get(timeout=max(.01,end-time.monotonic()))
    if frame is None:raise RuntimeError('SDK ended: '+''.join(stderr)[:1400])
    if frame.get('id')==i:
     if 'error' in frame:raise RuntimeError((method,frame['error']))
     return frame['result']
   raise TimeoutError(method)
  try:
   reject={}
   for route,model in [('weyai','weyai-chat'),('weyai-anthropic','weyai-claude')]:
    try:rpc('init/'+route,'initialize',{'cwd':'/tmp/home','provider':route,'model':model})
    except RuntimeError as exc:
     method,wire=exc.args[0];assert method=='initialize' and wire=={'code':-32603,'message':f'no adapter registered for provider "{route}"'};reject[route]=wire
    else:raise AssertionError('untouched upstream unexpectedly accepted WeyAi route')
   stop=rpc('preflight/end','shutdown',{});assert stop=={};obs['sdk-minimal']={'transport':'responding on stdio; initialization refused for both product routes, no credential supplied','rejected':reject,'shutdown':stop,'methods':['initialize','initialize','shutdown']}
  finally:
   p.stdin.close();exitcode=p.wait(timeout=35);th.join(1);te.join(1)
  obs['sdk-minimal']['exit']=exitcode;assert exitcode==0
  print(json.dumps({'scope':'upstream Linux transport only; no WeyAi overlay, IM, task, inference or employee service identity','image':IMAGE,'wheelSha256':WHEEL,'bindingSha256':digest(so),'observed':obs},ensure_ascii=True,indent=2))
if __name__=='__main__':main()
