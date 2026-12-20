"""Single paused local-model employee, disposable QA projects only. Not a production upgrader."""
import hashlib,json,os,re,subprocess as sp,sys,time
from pathlib import Path

root=Path.cwd();project=os.environ['DE_PROJECT']
assert __debug__ and re.fullmatch(r'/tmp/derc2\.[A-Za-z0-9]{8}',str(root)) and str(root)==os.environ['RC_QA_ROOT']
assert Path.home()==root/'home' and re.fullmatch('derc2[a-f0-9]{12}',project)
assert (root/'qa-owner').read_text().strip()==project
old,new,server=sys.argv[1:4];assert old!=new
state=Path.home()/'.local/state/weyai-de'/project
node=(state/'node-id').read_text().strip();assert re.fullmatch('[a-f0-9]{32}',node)
def docker(*a):return sp.check_output(['docker',*a],timeout=95,text=True).strip()
def inspect(c):return json.loads(docker('inspect',c))[0]
def vol(v):return json.loads(docker('volume','inspect',v))[0]
def run(code,*args,bindings):
    opts=[x for m in bindings for x in ['-v',m]]
    return docker('run','--rm','--pull','never','--network','none','--read-only','--user','0',*opts,'--entrypoint','python3',server,'-IB','-c',code,*args)

batch=os.getenv('RC_QA_BATCH')=='yes'
if batch and len(sys.argv)==4:
    assert os.getenv('RC_QA_INJECT') in ('fault','success') and not os.getenv('RC_QA_GRANTS')
    sources=docker('ps','-aq','--no-trunc','--filter','label=de.node='+node).splitlines()
    assert len(sources)==2
    employees=sorted(inspect(i)['Config']['Labels']['de.employee'] for i in sources)
    assert len(set(employees))==len(employees)
    def invoke(e,src,dst,step):
        sp.run([sys.executable,'-IB',__file__,src,dst,server,e,step],check=True,timeout=180)
    for employee in employees:invoke(employee,old,new,'check')
    print('PASS complete batch preflight',flush=True)
    done=[]
    try:
        for employee in employees:
            if done and os.environ['RC_QA_INJECT']=='fault':raise RuntimeError('injected failure between employees')
            invoke(employee,old,new,'apply');done.append(employee)
    except Exception:
        for employee in reversed(done):invoke(employee,new,old,'undo')
        for employee in employees:invoke(employee,old,new,'check')
        print('PASS all workers restored to source after batch failure',flush=True)
        sys.exit(42)
    for employee in employees:invoke(employee,new,old,'check')
    sys.exit(0)
selector=[]
if batch:
    employee,step=sys.argv[4:]
    assert re.fullmatch('e[a-f0-9]{20}',employee) and step in ('check','apply','undo')
    selector=['--filter','label=de.employee='+employee]
cid=docker('ps','-aq','--no-trunc','--filter','label=de.node='+node,*selector);assert re.fullmatch('[a-f0-9]{64}',cid)
c=inspect(cid);labels=c['Config']['Labels'];tenant,emp,assignment=[labels['de.'+k] for k in ['tenant','employee','assignment']]
name='de-client-'+hashlib.sha256((node+'\0'+tenant+'\0'+emp).encode()).hexdigest()[:40];data=name+'-data'
assert c['Name']=='/'+name and c['Image']==old==labels['de.image'] and labels['de.managed']=='de-node'
assert c['HostConfig']['NetworkMode']==project+'_managed' and c['State']['Health']['Status']=='healthy'
assert {m['Destination']:(m['Name'],m['RW']) for m in c['Mounts']}=={'/data':(data,True),'/run/secrets':(project+'_nodewrap',False)}
for v in ('server','node-state'):
    assert vol(project+'_'+v)['Labels']['com.docker.compose.project']==project
    assert not docker('ps','-q','--filter','volume='+project+'_'+v)
assert vol(project+'_nodewrap')['Labels']['de.owner']==project
ownership={k:v for k,v in labels.items() if k.startswith('de.')}
assert vol(data)['Labels']==ownership and docker('ps','-aq','--no-trunc','--filter','volume='+data)==cid
assert docker('image','inspect','-f','{{.Id}}',new)==new
assert docker('exec',cid,'python3','-IB','-c',"import json;v=json.load(open('/data/control.json'));assert v['status']=='paused' and v['boot']['employee']==__import__('sys').argv[1] and v['boot']['modelName']==__import__('sys').argv[2]",emp,'openai/gpt-6.2-sol' if os.getenv('RC_QA_GRANTS')=='yes' else 'qwen2.5:1.5b')==''
if batch and step=='check':
    run("""import sqlite3,sys,json
node,emp,assignment,old,cid=sys.argv[1:]
db=sqlite3.connect('file:/db/fleet.sqlite?mode=ro',uri=True)
r=db.execute('SELECT p.node,p.assignment,p.container,p.stage,s.status,s.profile FROM placements20 p JOIN slots s ON p.employee=s.id AND p.tenant=s.tenant WHERE p.employee=?',(emp,)).fetchone()
assert r[:5]==(node,assignment,cid,'paused','paused') and json.loads(r[5])['imageId']==old""",node,emp,assignment,old,cid,bindings=[project+'_server:/db:ro'])
    sys.exit(0)
backup=project+'_snapshot_'+old[7:19]+'_'+emp+'_'+cid[:12];assert not docker('volume','ls','-q','--filter','name=^'+backup+'$')
assert docker('volume','create','--label','de.owner='+project,backup)==backup
copy='''import os,hashlib,shutil,stat
from pathlib import Path
src,dst=Path('/src'),Path('/dst');assert not any(dst.iterdir())
def manifest(root):
 out={}
 for f in [root,*root.rglob('*')]:
  s=f.lstat();assert stat.S_ISDIR(s.st_mode) or (stat.S_ISREG(s.st_mode) and s.st_nlink==1)
  out[f.relative_to(root)]=(s.st_mode,s.st_uid,s.st_gid,hashlib.sha256(f.read_bytes()).digest() if f.is_file() else None)
 return out
items=manifest(src)
for rel,(mode,uid,gid,digest) in items.items():
 f=dst/rel
 if digest is None:f.mkdir(exist_ok=True)
 else:shutil.copyfile(src/rel,f)
 os.chown(f,uid,gid);f.chmod(stat.S_IMODE(mode))
assert manifest(dst)==items and (dst/'employee/requests.sqlite').is_file();print('PASS full volume readback',len(items))'''
docker('stop','-t','60',cid);assert inspect(cid)['State']['Status']=='exited'
print(run(copy,bindings=[data+':/src:ro',backup+':/dst']))
assert not docker('ps','-q','--filter','volume='+data)
docker('rm',cid);docker('volume','rm',data)
ownership['de.image']=new
assert docker('volume','create',*[x for k,v in ownership.items() for x in ('--label',k+'='+v)],data)==data
print(run(copy,bindings=[backup+':/src:ro',data+':/dst']))
run('''import json,sys,os
p='/state/policy';v=json.load(open(p));assert v['imageId'] in sys.argv[1:3] if len(sys.argv)==4 else v['imageId']==sys.argv[1];v['imageId']=sys.argv[2];os.umask(0o077)
with open(p+'.next','x') as f:json.dump(v,f);f.flush();os.fsync(f.fileno())
os.replace(p+'.next',p)''',old,new,*(['batch'] if batch else []),bindings=[project+'_node-state:/state'])
params=dict(DE_TRANSITION_QA=project,QA_IMAGE=new,QA_NODE=node,QA_TENANT=tenant,QA_EMPLOYEE=emp,QA_ASSIGNMENT=assignment,WSL_DISTRO_NAME=os.getenv('WSL_DISTRO_NAME',''))
print(docker('run','--rm','--pull','never','--user','0','--network','none','--cap-drop','ALL','--read-only',*[x for k,v in params.items() for x in ('-e',k+'='+v)],'-v','/var/run/docker.sock:/var/run/docker.sock','-v',project+'_node-state:/node-state:ro','-v',project+'_nodewrap:/node-keys:ro','-v',str(root/'ensure.test')+':/ensure:ro','--entrypoint','/ensure',server,'-test.run','^TestRCWorkerEnsure$','-test.v'))
for _ in range(55):
    actual=inspect(name)
    if actual['State']['Health']['Status']=='healthy':break
    time.sleep(1)
else:raise RuntimeError('replacement health')
assert actual['Id']!=cid and actual['Image']==new and actual['Config']['Labels']['de.assignment']==assignment
run('''import json,sqlite3,sys
t,e,n,a,old,new,cid,replacement=sys.argv[1:]
db=sqlite3.connect('/db/org.sqlite');db.execute("ATTACH DATABASE '/db/fleet.sqlite' AS f")
with db:
 db.execute('BEGIN IMMEDIATE')
 profile=json.loads(db.execute("SELECT profile FROM f.slots WHERE tenant=? AND id=? AND status='paused'",(t,e)).fetchone()[0]);assert profile['imageId']==old and profile['nodeId']==n
 profile['imageId']=new
 assert db.execute('UPDATE f.slots SET profile=? WHERE tenant=? AND id=?',(json.dumps(profile),t,e)).rowcount==1
 assert db.execute('UPDATE node_assignments20 SET image=? WHERE tenant=? AND employee=? AND node=? AND assignment=? AND image=?',(new,t,e,n,a,old)).rowcount==1
 assert db.execute("UPDATE f.placements20 SET container=? WHERE tenant=? AND employee=? AND node=? AND assignment=? AND container=? AND stage='paused'",(replacement,t,e,n,a,cid)).rowcount==1''',tenant,emp,node,assignment,old,new,cid,actual['Id'],bindings=[project+'_server:/db'])
print('PASS image cutover',old[7:19],new[7:19],cid[:12],actual['Id'][:12])
