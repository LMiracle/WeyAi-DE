"""Isolated WSL read syscall observer. No DB/model, no secrets, no network requests.
Run locally in WSL from the project root. Mounts live only inside a new namespace.
"""
import collections,hashlib,json,os,re,shutil,signal,subprocess as sp,sys,tempfile
from pathlib import Path
H=Path(__file__).resolve().parent; ROOT=H.parents[2]; PROD=ROOT/'de-client/tools/weekly-sales'; FIX=ROOT/'qa/fixtures/sales-week'
NODE=Path('/root/.nvm/versions/node/v24.14.1/bin/node'); SID={'A':'de-aaaaaaaaaaaaaaaaaaaaaaaa','B':'de-bbbbbbbbbbbbbbbbbbbbbbbb'}
def check(ok,msg):
 if not ok:raise ValueError(msg)
def sendobj(p,obj):
 tmp=p.with_suffix('.new');tmp.write_text(json.dumps(obj),encoding='utf8');tmp.chmod(0o444);os.replace(tmp,p)
def local(root):
 check(os.geteuid()==0 and root.parent==H and root.is_dir() and not root.is_symlink() and not any(root.iterdir()),'private test root');check(os.getpid()==1 and not Path('/proc/net/route').read_text().splitlines()[1:],'need isolated pid and network');sp.run(['mount','-t','tmpfs','-o','size=160m,nosuid,nodev','tmpfs',root],check=True);root.chmod(0o755)
 for p in [NODE,H/'os-probe.mjs',PROD/'core.mjs',PROD/'aggregate.mjs']:
  q=root/p.name;shutil.copyfile(p,q);q.chmod(0o555 if p==NODE else 0o444)
 mk=root/'markers';mk.mkdir();log=root/'trace';log.mkdir();os.chown(log,65534,65534)
 for n in range(1,10):
  for edge in ['begin-','end-']:(mk/(edge+str(n))).touch(mode=0o444)
 basegr={}; rows=[]; physical=[]
 for org in ('A','B'):
  base=root/org;base.mkdir();cfg=base/'cfg';cfg.mkdir();tables=base/'tables';tables.mkdir();ident=dict(org_id=org,employee_id=org+'-sales',instance_id='inst-'+org.lower());sendobj(cfg/'binding.json',{**ident,'session_id':SID[org]});g={**ident,'revision':1,'enabled':True,'datasets':['weekly-sales'],'week_start':'2026-11-30','utc_offset':'+08:00'};basegr[org]=g;sendobj(cfg/'grants.json',g)
  for k in ('sales.csv','refunds.csv'):
   data=(FIX/k).read_bytes();
   if org=='B' and k=='sales.csv':
    old='华东,100'.encode();check(data.count(old)==1,'control marker');data=data.replace(old,'华东,103'.encode())
   q=tables/k;q.write_bytes(data);q.chmod(0o444)
  sp.run(['mount','--bind',tables,tables],check=True);sp.run(['mount','-o','remount,bind,ro,nosuid,nodev,noexec',tables],check=True);check(os.statvfs(tables).f_flag&os.ST_RDONLY,'data mount not readonly')
 def seq(org,cases):
  trace=log/(org+'.trace');argv=['setpriv','--reuid=65534','--regid=65534','--clear-groups','--bounding-set=-all','--no-new-privs','strace','-f','-qq','-s','320','-e','trace=open,openat,openat2','-o',str(trace),str(root/'node'),str(root/'os-probe.mjs'),str(root),org];cfg=root/org/'cfg';limit='weekly-sales';g=basegr[org];env={'PATH':'/usr/bin:/bin','LANG':'C.UTF-8','HOME':'/nonexistent'}
  with sp.Popen(argv,cwd=root,text=True,encoding='utf8',stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.PIPE,env=env) as p:
   for n,name,state,session,ds,view in cases:
    if state is not None:sendobj(cfg/'grants.json',{**g,**state})
    args={'dataset':ds,'view':view};p.stdin.write(json.dumps({'n':n,'args':args,'session':session})+'\n');p.stdin.flush();line=p.stdout.readline();check(line,'child failed');r=json.loads(line);r['case']=name;r['org']=org;rows.append(r)
   p.stdin.close();p.stdin=None;out,err=p.communicate(timeout=20);check(p.returncode==0 and out=='','child exit')
  active=None;rights=[]
  for l in trace.read_text(encoding='utf8').splitlines():
   paths=re.findall(r'"([^"\n]+)"',l)
   for path in paths:
    if path.startswith(str(mk)+'/begin-'):check(active is None,'nested');active=int(path.rsplit('-',1)[-1]);rights=[]
    elif path.startswith(str(mk)+'/end-'):check(active==int(path.rsplit('-',1)[-1]),'phase');physical.append({'n':active,'actualOpenSyscalls':rights});active=None
    elif path.startswith(str(root)+'/') and '/tables/' in path:
     check(active is not None,'unbound data open');rel=Path(path).relative_to(root);check(len(rel.parts)==3 and rel.parts[1]=='tables','bad trace');rights.append({'org':rel.parts[0],'file':rel.name,'readOnlyFlag':'O_RDONLY' in l,'noFollow':'O_NOFOLLOW' in l})
  check(active is None,'unclosed trace')
 a,b=SID['A'],SID['B'];w='weekly-sales';seq('A',[(1,'allowed-total',None,a,w,'total'),(2,'other-dataset',None,a,'other-sales','total'),(3,'foreign-session',None,b,w,'total'),(4,'revoked-after-success',{'enabled':False,'revision':2},a,w,'total'),(5,'rebound-to-other-org',{'org_id':'B','employee_id':'B-sales','instance_id':'inst-b','revision':3},a,w,'total'),(6,'restored-region',{'revision':4},a,w,'region'),(7,'invalid-view',None,a,w,'rows')]);seq('B',[(8,'B-allowed-control',None,b,w,'total'),(9,'A-session-on-B',None,a,w,'total')]); check(len(rows)==len(physical)==9,'missing evidence');print(json.dumps({'scope':'isolated Linux process direct product core; not a DSH turn','node':sp.check_output([str(root/'node'),'--version'],text=True).strip(),'sourceNodeSha256':hashlib.sha256(NODE.read_bytes()).hexdigest(),'production':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in [PROD/'core.mjs',PROD/'aggregate.mjs']},'readOnlyMounts':True,'rows':rows,'syscalls':physical},ensure_ascii=True))
if __name__=='__main__':
 if len(sys.argv)==3 and sys.argv[1]=='--inside':local(Path(sys.argv[2]))
 else:
  with tempfile.TemporaryDirectory(prefix='.os-probe-',dir=H) as d:
   cmd=['unshare','--mount','--net','--pid','--fork','--kill-child','--mount-proc','--propagation','private',sys.executable,'-I','-B',str(H/'os_probe.py'),'--inside',d];p=sp.Popen(cmd,start_new_session=True)
   try:code=p.wait(timeout=75)
   except sp.TimeoutExpired:os.killpg(p.pid,signal.SIGKILL);p.wait();raise
   sys.exit(code)
