#!/bin/bash
set -euo pipefail
umask 077
mode=${3:-fixed}
case "${4:-2.0.0-rc.5.5}" in
  2.0.0-rc.5.5|2.0.0-rc.7) export QA_UPGRADE_VERSION=${4:-2.0.0-rc.5.5};;
  *) exit 2;;
esac
fixture=$(realpath "$(dirname "$0")/model_fixture.py");export fixture
archive=$(realpath "$1");pin=$2
[[ $pin =~ ^[0-9a-f]{64}$ && $(sha256sum "$archive"|cut -d' ' -f1) == "$pin" ]]
work=$(mktemp -d /tmp/derc4.XXXXXXXX);export DE_PROJECT=derc4$(openssl rand -hex 6)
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
unzip -q "$archive"
export DE_SERVER_PORT=29771 DE_MEMBER_PORT=29772
bash stack.sh check
cp README.md original;printf '!' >>README.md
if bash stack.sh check >/dev/null 2>&1;then exit 1;fi
mv original README.md;echo 'PASS payload tamper refused'
bash stack.sh load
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
  def worker():return docker("ps","-q","--no-trunc","--filter","label=de.node="+nid,"--filter","label=de.employee="+eid)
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
  def restart(expected,grant):
   global session
   before=post("nodeList",tenantId=t)["nodes"][0]["seq"]
   sp.run(["bash","stack.sh","stop"],check=True)
   assert docker("inspect","-f","{{.State.Status}}",original)=="exited"
   assert not docker("ps","-q","--filter","label=com.docker.compose.project="+os.environ["DE_PROJECT"])
   sp.run(["bash","stack.sh","up"],check=True)
   session=post("login",username="admin",password=p)["session"]
   for _ in range(45):
    row=post("nodeList",tenantId=t)["nodes"][0]
    if row["nodeId"]==nid and row["seq"]>before and row["status"]=="online":break
    time.sleep(1)
   else:raise RuntimeError("stale heartbeat")
   assert worker()==original and identity()==pinned
   assert docker("inspect","-f","{{.State.Health.Status}}",original)=="healthy"
   wait_for("status",expected);wait_for("modelGrant",grant)
   print("PASS managed restart",expected,grant,before,row["seq"],flush=True)
  roundtrip("before")
  prior=original;old_volume=pinned
  request=os.urandom(16).hex()
  assert post("batchUpgrade",tenantId=t,ids=[eid],version=os.environ["QA_UPGRADE_VERSION"],requestId=request)["requestId"]==request
  def stage(field,want):
   for _ in range(240):
    e=next(r for r in post("state",tenantId=t)["employees"] if r["id"]==eid)
    data=e.get(field) or {};actual=data.get("status",data.get("stage"))
    if actual==want:return e
    if actual in ("failed","unknown","blocked","rolledBack"):raise RuntimeError(data.get("error"))
    time.sleep(1)
   raise RuntimeError(field)
  row=stage("rollout","done");assert row["status"]=="running" and row["rollout"]["request"]!=request
  assert row["rollout"]["version"]==os.environ["QA_UPGRADE_VERSION"]
  history=post("state",tenantId=t)["batchHistory"]
  assert history[0]["requestId"]==request and history[0]["stage"]=="done" and history[0]["completed"]==1
  overview=post("serverOverview");assert any(node["nodeId"]==nid for node in overview["nodes"])
  print("PASS batch upgrade, history and inventory")
  original=worker();pinned=identity();assert len(original)==64 and prior!=original and pinned.split()[1]!=old_volume.split()[1]
  assert docker("inspect","-f","{{.State.Status}} {{.HostConfig.RestartPolicy.Name}}",prior)=="exited no"
  assert docker("inspect","-f","{{.Image}}",original)==row["workerImage"]==json.load(open("images.json"))["candidate"]
  roundtrip("upgraded");print("PASS candidate image and new volume",flush=True)
  assert row["retention53"]["days"]==0
  policy=post("retentionSave",tenantId=t,id=eid,days=7,keep=2,revision=0)
  req=os.urandom(16).hex();post("manualBackup",tenantId=t,id=eid,requestId=req)
  saved=stage("rollout","done");assert saved["rollout"]["request"]==req and saved["status"]=="running"
  snap=saved["snapshots53"][0];assert snap["source"]==snap["target"]==saved["workerImage"]
  post("snapshotVerify",tenantId=t,id=eid,snapshot=snap["taskId"],requestId=os.urandom(16).hex())
  for _ in range(75):
   current=next(r for r in post("state",tenantId=t)["employees"] if r["id"]==eid)
   if current["snapshots53"][0]["validation"]=="verified":break
   time.sleep(1)
  else:raise RuntimeError("backup verification")
  preview=post("retentionPreview",tenantId=t,id=eid)
  assert preview["total"]==2 and preview["candidates"]==0 and {r["reason"] for r in preview["items"]}=={"upgrade","manual"},preview["total"]
  assert worker()==original and identity()==pinned
  restart("running","granted");roundtrip("after")
  assert post("retentionPreview",tenantId=t,id=eid)==preview and preview["policy"]==policy
  print("PASS manual snapshot, signed verification, retention and restart readback",flush=True)
  post("revokeModel",tenantId=t,id=eid);wait_for("modelGrant","revoked")
  restart("paused","revoked")
  try:post("resume",tenantId=t,id=eid)
  except h.HTTPError as err:assert err.code==403
  else:raise AssertionError("revoked worker resumed")
  post("archiveEmployee",tenantId=t,id=eid);wait_for("status","retired")
  print("PASS dynamic employee activated, revoked resume denied, archived",flush=True)
  if os.environ["mode"]=="mixed":
   url="https://fixture.invalid/v1";post("setBaseUrl",url=url)
   eid=post("onboard",tenantId=t,owner=owner,name="KnowledgeQA",role="QA",nodeId=nid,requestId=os.urandom(16).hex(),modelName="openai/gpt-6.2-sol",expectedBaseUrl=url,apiKey=os.urandom(32).hex(),dshWorkspace=True)["id"]
   wait_for("status","running");original=worker();pinned=identity()
   post("revokeModel",tenantId=t,id=eid);wait_for("modelGrant","revoked")
   for rev,libs in enumerate([["manual"],[]]):
    params=dict(tenantId=t,id=eid,user="QAUser" if libs else "",libraries=libs,revision=rev)
    assert post("kbPolicy",**params)["status"]=="pending"
    wait_for("kbRevision",rev+1);wait_for("kbLibraries",libs)
    wait_for("modelGrant","revoked")
    if rev==0:restart("paused","revoked")
    script="import sys,json;d=json.load(open(\"/data/control.json\"));assert d[\"kbRevision\"]==int(sys.argv[1]);assert (d[\"kbPolicy\"] or {}).get(\"libraries\",[])==json.loads(sys.argv[2])"
    docker("exec",original,"python3","-IB","-c",script,str(rev+1),json.dumps(libs))
   post("replaceKey",tenantId=t,id=eid,revision=0,apiKey=os.urandom(32).hex());wait_for("keyRevision",1)
   post("archiveEmployee",tenantId=t,id=eid);wait_for("status","retired")
   print("PASS same-package KB grant/restart/revoke, key rotation, archive; no paid requests",flush=True)
post("logout")
print("PASS tenant",sys.argv[1],os.environ["mode"])' "$1"
}
probe first
workers=$(docker ps -q --filter "label=com.docker.compose.project=$DE_PROJECT" --filter label=com.docker.compose.service=worker1 | wc -l)
if [[ $mode == dynamic ]];then [[ $workers == 0 ]];else [[ $workers == 1 ]];fi
bash stack.sh stop
bash stack.sh up
probe restart
bash stack.sh status
if [[ $mode != fixed ]];then
 bash stack.sh stop;bash stack.sh up
 nid=$(cat "$HOME/.local/state/weyai-de/$DE_PROJECT/node-id")
 [[ -z $(docker ps -q --filter "label=de.node=$nid") ]];echo 'PASS archived stays off'
fi
bash stack.sh stop
echo "PASS $QA_UPGRADE_VERSION $mode"