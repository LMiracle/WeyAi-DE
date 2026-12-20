#!/bin/bash
set -euo pipefail
umask 077
mode=dynamic
unset RC_QA_WORKER RC_QA_GRANTS RC_QA_BATCH
if [[ ${3:-} == --batch ]];then export RC_QA_BATCH=yes;fi
if [[ ${3:-} == --grants ]];then export RC_QA_GRANTS=yes;fi
if [[ ${3:-} == --batch || ${3:-} == --worker || ${3:-} == --grants ]];then
 export RC_QA_WORKER=yes
 binary=$(realpath "$(dirname "$0")/../../../dist/node20/rc-transition.test")
fi
export driver=$(realpath "$(dirname "$0")/rc_control_switch.sh")
next=$(realpath "$2")
[[ $(sha256sum "$next"|cut -d' ' -f1) == 7b73122027d7ff6afe9aeaab130d234245b4d50834e8a8792f9b2b15c060f0e5 ]]
fixture=$(realpath "$(dirname "$0")/model_fixture.py");export fixture
archive=$(realpath "$1");pin=25facba33108b31c644ae6e68cc6ec302a7649627e5af88623b1aa99bb83e03a
[[ $pin =~ ^[0-9a-f]{64}$ && $(sha256sum "$archive"|cut -d' ' -f1) == "$pin" ]]
work=$(mktemp -d /tmp/derc2.XXXXXXXX);export DE_PROJECT=derc2$(openssl rand -hex 6)
export DOCKER_CONFIG=${DOCKER_CONFIG:-$HOME/.docker} HOME=$work/home
mkdir "$HOME";cd "$work"
[[ -z $(docker ps -aq --filter label=com.docker.compose.project="$DE_PROJECT") ]]
cleanup(){
 set +e
 for c in $(docker ps -aq --filter "label=rc2.fixture=$DE_PROJECT");do docker rm -fv "$c" >/dev/null;done
 idfile="$HOME/.local/state/weyai-de/$DE_PROJECT/node-id"
 if [[ -f $idfile ]]; then
  nid=$(cat "$idfile")
  if [[ $nid =~ ^[a-f0-9]{32}$ ]]; then
   docker ps -a --filter "label=de.node=$nid" --format '{{.Names}} {{.Status}}'
   for c in $(docker ps -aq --filter "label=de.node=$nid");do
    docker inspect -f '{{json .Mounts}} {{json .Config.Labels}} {{.State.Error}} {{json .HostConfig.Mounts}}' "$c"
   done
   docker volume ls -q --filter "label=de.node=$nid"
   for c in $(docker ps -aq --filter "label=de.node=$nid");do docker logs "$c" 2>&1 | grep -E 'Error|Exception|failed' | cut -c1-100 | tail -4;done
   for c in $(docker ps -aq --filter "label=de.node=$nid");do docker rm -fv "$c" >/dev/null;done
   for vol in $(docker volume ls -q --filter "label=de.node=$nid");do docker volume rm "$vol" >/dev/null;done
  fi
 fi
 for cid in $(docker ps -aq --filter label=com.docker.compose.project="$DE_PROJECT");do docker rm -fv "$cid" >/dev/null;done
 for v in $(docker volume ls -q --filter label=com.docker.compose.project="$DE_PROJECT");do docker volume rm "$v" >/dev/null;done
 for v in $(docker volume ls -q --filter label=de.owner="$DE_PROJECT");do docker volume rm "$v" >/dev/null;done
 for n in $(docker network ls -q --filter label=com.docker.compose.project="$DE_PROJECT");do docker network rm "$n" >/dev/null;done
 cd /;rm -rf -- "$work"
}
trap cleanup EXIT
if [[ ${RC_QA_WORKER:-} == yes ]];then
 install -m 755 "$binary" ensure.test
 printf '%s' "$DE_PROJECT" >qa-owner
fi
unzip -q "$archive"
unzip -q "$next" -d next
(cd next && DE_PROJECT=derc3check bash stack.sh check)
chmod 755 next/bin/de-node-rc3
export RC_QA_ROOT=$work
export DE_SERVER_PORT=29771 DE_MEMBER_PORT=29772
bash stack.sh check
cp README.md original;printf '!' >>README.md
if bash stack.sh check >/dev/null 2>&1;then exit 1;fi
mv original README.md;echo 'PASS payload tamper refused'
if [[ $mode == fixed ]];then bash stack.sh load;fi
bash stack.sh init "$mode"
if bash stack.sh init >/dev/null 2>&1;then exit 1;fi
bash stack.sh up
password=$(openssl rand -hex 20);printf '%s\n' "$password" | bash stack.sh admin
export mode
probe(){
 printf '%s' "$password" | python3 -IB -c 'import ssl,sys,os,json,time,subprocess as sp,urllib.request as h,pathlib
state=pathlib.Path.home()/".local/state/weyai-de"/os.environ["DE_PROJECT"]
managed=os.environ["mode"]!="fixed"
base=("https" if managed else "http")+"://127.0.0.1:29771/api/"
ctx=ssl.create_default_context(cafile=str(state/"control/ca")) if managed else None
session=""
def post(op,**body):
 req=h.Request(base+op,json.dumps(body).encode(),{"Authorization":"Bearer "+session,"Content-Type":"application/json"});return json.load(h.urlopen(req,context=ctx,timeout=15))
p=sys.stdin.read();session=post("login",username="admin",password=p)["session"]
if sys.argv[1]=="first":post("createTenant",name="QA")
tenant,=post("state")["tenants"];assert tenant["name"]=="QA";t=tenant["id"]
if managed:
 if sys.argv[1]=="first":
  inv=post("nodeInvite",tenantId=t,name="QA Linux")
  sp.run(["bash","stack.sh","enroll"],input=json.dumps({k:inv[k] for k in ("tenantId","nodeId","token")}).encode(),check=True)
 for i in range(45):
  nodes=post("nodeList",tenantId=t)["nodes"]
  if len(nodes)==1 and nodes[0]["status"]=="online" and nodes[0]["seq"]>=(1 if sys.argv[1]=="first" else 2):break
  time.sleep(1)
 else:raise RuntimeError("no heartbeat")
 assert nodes[0]["nodeId"]==(state/"node-id").read_text().strip();print("PASS signed heartbeat",nodes[0]["seq"])
 if sys.argv[1]=="restart":
  dept=post("createDepartment",tenantId=t,name="QA")["id"]
  owner=post("createMember",tenantId=t,department=dept,name="QA owner")["id"]
  assert post("bindWey",tenantId=t,id=owner,orgId="QAOrg",userId="QAUser")["sync"]=="synced"
  nid=nodes[0]["nodeId"]
  grants=os.getenv("RC_QA_GRANTS")=="yes"
  if grants:
   url="https://fixture.invalid/v1";post("setBaseUrl",url=url)
   firstkey=os.urandom(32).hex()
   eid=post("onboard",tenantId=t,owner=owner,name="Dynamic",role="Test",nodeId=nid,requestId=os.urandom(16).hex(),modelName="openai/gpt-6.2-sol",expectedBaseUrl=url,apiKey=firstkey,dshWorkspace=True)["id"]
  else:
   eid=post("onboard",tenantId=t,owner=owner,name="Dynamic",role="Test",nodeId=nid,requestId=os.urandom(16).hex(),modelName="qwen2.5:1.5b")["id"]
  def wait_for(field,value):
   for _ in range(70):
    row=next(r for r in post("state",tenantId=t)["employees"] if r["id"]==eid)
    if row.get(field)==value:return
    if row.get("taskError") or row.get("lifecycleError"):raise RuntimeError(row.get("taskError") or row.get("lifecycleError"))
    time.sleep(1)
   raise RuntimeError(field)
  wait_for("status","running")
  def docker(*args):return sp.check_output(["docker",*args],text=True).strip()
  def worker():return docker("ps","-aq","--no-trunc","--filter","label=de.node="+nid,"--filter","label=de.employee="+eid)
  project=os.environ["DE_PROJECT"]
  server_image=json.load(open("images.json"))["server"]
  model=docker("run","--rm","-d","--pull","never","--label","rc2.fixture="+project,"--network",project+"_managed","--network-alias","host.docker.internal","-v",os.environ["fixture"]+":/fixture.py:ro","--entrypoint","python3",server_image,"-IB","/fixture.py")
  def message(text):
   im=docker("ps","-q","--filter","label=com.docker.compose.project="+project,"--filter","label=com.docker.compose.service=im")
   script="""const crypto=require("node:crypto"),b=JSON.parse(require("node:fs").readFileSync(0));
const hash=crypto.createHash("sha256").update("wey:QAOrg:QAUser").digest("hex");
async function call(op,rev,body){const m=hash+"."+rev+"."+Math.floor(Date.now()/1000);const mac=crypto.createHmac("sha256",process.env.DE_IM_SIGNING_KEY).update(m+"."+op).digest("hex");
const r=await fetch("http://127.0.0.1:8080/member/"+op,{method:"POST",headers:{"Content-Type":"application/json","Authorization":"Bearer "+m+"."+mac},body:JSON.stringify(body)});if(!r.ok)throw Error(op+" "+r.status);return r.json()}
(async()=>{const {revision}=await call("me","init",{});console.log(JSON.stringify(await call(b.text?"send":"history",revision,b)))})()"""
   return json.loads(sp.check_output(["docker","exec","-i",im,"node","-e",script],input=json.dumps(dict(employee=eid,text=text)).encode()))
  expected={}
  def roundtrip(label):
   marker="1234567890abcdef-"+label;mid=message("NODE-PROBE "+marker)["id"];expected[mid]="NODE-VERIFIED "+marker
   for _ in range(45):
    rows=message("")["rows"]
    if any(x["quote"]==mid for x in rows):break
    time.sleep(.7)
   for origin,body in expected.items():assert [(x["author"],x["body"]) for x in rows if x["quote"]==origin]==[(eid,body)],"reply mismatch"
   print("PASS quoted IM reply",label,len(expected),flush=True)
  original=worker();assert len(original)==64
  def identity():return docker("inspect","-f","{{.Id}} {{range .Mounts}}{{if eq .Destination \"/data\"}}{{.Name}}{{end}}{{end}}",original)
  pinned=identity();assert pinned.endswith("-data")
  def service(role):return docker("ps","-q","--filter","label=com.docker.compose.project="+project,"--filter","label=com.docker.compose.service="+role)
  def identity_state():
   return docker("exec",service("node"),"python3","-IB","-c", "import hashlib,json;v=json.load(open(\"/node-state/identity.json\"));v.pop(\"Seq\",None);v.pop(\"Last\",None);print(hashlib.sha256(json.dumps(v,sort_keys=True).encode()).hexdigest())")
  full=os.getenv("RC_QA_WORKER")=="yes"
  def marker(label,write=False):
   code="import sys,pathlib;p=pathlib.Path(\"/data/employee/files/\"+sys.argv[1]);p.open(\"x\").write(sys.argv[2]) if sys.argv[3] else None;assert p.read_text()==sys.argv[2]"
   docker("exec",worker(),"python3","-IB","-c",code,label,eid,"1" if write else "")
  if full:marker("source.txt",True)
  stamp=identity_state();boot=docker("inspect","-f","{{.State.StartedAt}}",original)
  def transition(direction):
   global session,original,pinned
   prior=post("nodeList",tenantId=t)["nodes"][0]["seq"]
   sp.run(["bash",os.environ["driver"],direction],check=True)
   session=post("login",username="admin",password=p)["session"]
   for _ in range(55):
    nodes=post("nodeList",tenantId=t)["nodes"]
    if len(nodes)==1 and nodes[0]["nodeId"]==nid and nodes[0]["seq"]>prior and nodes[0]["status"]=="online":break
    time.sleep(1)
   else:raise AssertionError("no fresh heartbeat")
   if full:
    replacement=worker();assert len(replacement)==64 and replacement!=original and identity_state()==stamp
    pin=json.load(open("next/images.json" if direction=="upgrade" else "images.json"))["worker"]
    assert docker("inspect","-f","{{.Image}}",replacement)==pin
    original=replacement;pinned=identity();marker("source.txt")
    if direction=="upgrade":marker("new.txt",True)
    else:marker("new.txt");print("PASS new and old workspace files after rollback")
    print("PASS",direction,"dynamic identity retained and fresh heartbeat",prior,nodes[0]["seq"],flush=True)
    return
   assert identity_state()==stamp and worker()==original and identity()==pinned
   assert docker("inspect","-f","{{.State.StartedAt}}",original)==boot
   print("PASS",direction,"node identity, employee ID, original volume, Worker never restarted, heartbeat",prior,nodes[0]["seq"],flush=True)
  if os.getenv("RC_QA_BATCH")=="yes":
   first=eid
   eid=post("onboard",tenantId=t,owner=owner,name="Second",role="Review",nodeId=nid,requestId=os.urandom(16).hex(),modelName="qwen2.5:1.5b")["id"]
   wait_for("status","running");employees=sorted([first,eid]);hist={e:{} for e in employees}
   originals={};assignments={}
   def binding():return docker("inspect","-f","{{index .Config.Labels \"de.assignment\"}}",worker())
   for eid in employees:
    originals[eid]=worker();assignments[eid]=binding();expected=hist[eid]
    if eid!=first:marker("source.txt",True)
    roundtrip("initial");post("pause",tenantId=t,id=eid);wait_for("status","paused")
   for phase in ("fault","success"):
    prior=post("nodeList",tenantId=t)["nodes"][0]["seq"]
    result=sp.run(["bash",os.environ["driver"],"upgrade"],env=dict(os.environ,RC_QA_INJECT=phase))
    assert result.returncode==(42 if phase=="fault" else 0),result.returncode
    session=post("login",username="admin",password=p)["session"]
    for _ in range(55):
     nodes=post("nodeList",tenantId=t)["nodes"]
     if len(nodes)==1 and nodes[0]["nodeId"]==nid and nodes[0]["seq"]>prior:break
     time.sleep(1)
    else:raise AssertionError("no fresh heartbeat")
    assert identity_state()==stamp
    pin=json.load(open("images.json" if phase=="fault" else "next/images.json"))["worker"]
    for index,eid in enumerate(employees):
     expected=hist[eid];wait_for("status","paused");assert binding()==assignments[eid]
     assert docker("inspect","-f","{{.Image}}",worker())==pin
     assert (worker()==originals[eid])==(phase=="fault" and index==1)
     marker("source.txt");marker("after-fault.txt",phase=="fault")
     post("resume",tenantId=t,id=eid);wait_for("status","running");roundtrip(phase)
     if phase=="fault":post("pause",tenantId=t,id=eid);wait_for("status","paused")
     else:
      post("revokeModel",tenantId=t,id=eid);wait_for("modelGrant","revoked")
      post("archiveEmployee",tenantId=t,id=eid);wait_for("status","retired")
    print("PASS batch",phase,"two original assignments and independent workspaces",flush=True)
  elif grants:
   def assert_key(secret,revision):
    script="""import json,sys,subprocess,hmac
v=json.load(open("/data/control.json"));b=v["boot"];assert v.get("keyRevision",0)==int(sys.argv[1]);assert v["status"]=="paused"
packet=dict(scope=[b["tenant"],b["employee"],"gpt-6.2-sol",b["weyEndpoint"]],packet=b["sealedGrant"])
raw=subprocess.run(["node","/app/grant16.mjs","open"],input=json.dumps(packet).encode(),capture_output=True,check=True).stdout
assert hmac.compare_digest(raw,sys.stdin.buffer.read())"""
    sp.run(["docker","exec","-i",original,"python3","-IB","-c",script,str(revision)],input=secret.encode(),check=True)
    assert secret not in json.dumps(post("state",tenantId=t))
   post("revokeModel",tenantId=t,id=eid);wait_for("modelGrant","revoked");assert_key(firstkey,0)
   transition("upgrade");assert_key(firstkey,0)
   latest=os.urandom(32).hex();post("replaceKey",tenantId=t,id=eid,revision=0,apiKey=latest);wait_for("keyRevision",1);assert_key(latest,1)
   post("kbPolicy",tenantId=t,id=eid,revision=0,user="QAUser",libraries=["manual"]);wait_for("kbRevision",1)
   assert sp.run(["bash",os.environ["driver"],"rollback"]).returncode==24
   assert worker()==original and identity_state()==stamp
   wait_for("kbLibraries",["manual"]);print("PASS live KB policy blocks downgrade without stopping services",flush=True)
   post("kbPolicy",tenantId=t,id=eid,revision=1,user="",libraries=[]);wait_for("kbRevision",2);wait_for("kbLibraries",[])
   transition("rollback");assert_key(latest,1);wait_for("modelGrant","revoked")
   try:post("resume",tenantId=t,id=eid)
   except h.HTTPError as err:assert err.code==403
   else:raise AssertionError("unexpected resume")
   post("grantModel",tenantId=t,id=eid);post("resume",tenantId=t,id=eid);wait_for("status","running")
   post("revokeModel",tenantId=t,id=eid);wait_for("modelGrant","revoked")
   post("archiveEmployee",tenantId=t,id=eid);wait_for("status","retired")
   print("PASS latest employee key restored, model grant remains revoked, explicit resume and retire; no inference")
  else:
   roundtrip("before")
   post("pause",tenantId=t,id=eid);wait_for("status","paused")
   transition("upgrade");wait_for("status","paused")
   post("resume",tenantId=t,id=eid);wait_for("status","running");roundtrip("upgraded")
   post("revokeModel",tenantId=t,id=eid);wait_for("modelGrant","revoked")
   transition("rollback");wait_for("status","paused");wait_for("modelGrant","revoked")
   try:post("resume",tenantId=t,id=eid)
   except h.HTTPError as err:assert err.code==403
   else:raise AssertionError("revoked worker resumed")
   post("grantModel",tenantId=t,id=eid);post("resume",tenantId=t,id=eid);wait_for("status","running");roundtrip("rollback")
   post("revokeModel",tenantId=t,id=eid);wait_for("modelGrant","revoked")
   post("archiveEmployee",tenantId=t,id=eid);wait_for("status","retired")
   print("PASS rolled back, retained revocation, explicit regrant, archive")
post("logout")
print("PASS tenant",sys.argv[1],os.environ["mode"])' "$1"
}
probe first
workers=$(docker ps -q --filter "label=com.docker.compose.project=$DE_PROJECT" --filter label=com.docker.compose.service=worker1 | wc -l)
if [[ $mode == dynamic ]];then [[ $workers == 0 ]];else [[ $workers == 1 ]];fi
bash stack.sh stop
bash stack.sh up
if [[ ${RC_QA_GRANTS:-} == yes ]];then
 # RC.2 has the API but no automatic recipient provisioning. Mount the public half only.
 state=$HOME/.local/state/weyai-de/$DE_PROJECT
 mkdir -m 755 "$state/control/recipients"
 nid=$(cat "$state/node-id");[[ $nid =~ ^[a-f0-9]{32}$ ]]
 image=$(awk -F '"' '$2=="server" {print $4}' images.json)
 printf '{}' | docker run --rm -i --pull never --network none -v "${DE_PROJECT}_nodewrap:/run/secrets:ro" --entrypoint node "$image" /enterprise/grant16.mjs public >"$state/control/recipients/$nid.pub"
 chmod 644 "$state/control/recipients/$nid.pub"
 grep -Eq '^[a-f0-9]{64}$' "$state/control/recipients/$nid.pub"
 bash "$driver" bootstrap
fi
probe restart
bash stack.sh status
bash stack.sh stop
echo 'PASS dynamic RC.2 -> RC.3 control -> RC.2'
