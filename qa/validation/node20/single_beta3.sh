#!/usr/bin/env bash
set -euo pipefail
umask 077
zip=$(realpath "$1");pin=$2
[[ $pin =~ ^[0-9a-f]{64}$ && $(sha256sum "$zip"|cut -d' ' -f1) == "$pin" ]]
repo=$(cd "$(dirname "$0")/../../.." && pwd);tool=$repo/deploy/enterprise20/beta3/employee.sh
test -f "$tool" || { echo 'missing cold backup command';exit 1; }
work=$(mktemp -d /tmp/debeta3.XXXXXXXX);from=debeta2$(openssl rand -hex 6);to=debeta2$(openssl rand -hex 6)
back=debeta2$(openssl rand -hex 6)
export DOCKER_CONFIG=${DOCKER_CONFIG:-$HOME/.docker} HOME=$work/home GNUPGHOME=$work/gnupg
mkdir "$HOME" "$GNUPGHOME";cd "$work"
cleanup(){
 set +e
 for project in "$from" "$to" "$back";do
  for x in $(docker ps -aq --filter label=qa.scope="$project");do docker rm -fv "$x" >/dev/null;done
  for cid in $(docker ps -aq --filter label=com.docker.compose.project="$project");do docker rm -fv "$cid" >/dev/null;done
  for v in $(docker volume ls -q --filter label=com.docker.compose.project="$project") $(docker volume ls -q --filter label=de.owner="$project");do docker volume rm "$v" >/dev/null;done
  for n in $(docker network ls -q --filter label=com.docker.compose.project="$project");do docker network rm "$n" >/dev/null;done
 done
 gpgconf --kill gpg-agent;cd /;rm -rf -- "$work"
}
trap cleanup EXIT
unzip -q "$zip";export DE_PROJECT=$from DE_SERVER_PORT=29871 DE_MEMBER_PORT=29872
bash stack.sh init;bash stack.sh up
pw=$(openssl rand -hex 20);printf '%s\n' "$pw"|bash stack.sh admin
openssl rand -hex 32 >backup.key;openssl rand -hex 32 >wrong.key
api(){
 printf '%s' "$pw"|python3 -IB -c 'import json,sys,urllib.request as h
session=""
def post(op,**args):
 req=h.Request("http://127.0.0.1:29871/api/"+op,json.dumps(args).encode(),{"Content-Type":"application/json","Authorization":"Bearer "+session});return json.load(h.urlopen(req,timeout=35))
session=post("login",username="admin",password=sys.stdin.read())["session"]
if sys.argv[1]=="seed":
 t=post("createTenant",name="ColdQA")["id"];d=post("createDepartment",tenantId=t,name="QA")["id"];m=post("createMember",tenantId=t,department=d,name="Tester")["id"];e=post("onboard",tenantId=t,name="Demo",role="Assistant",owner=m,modelName="qwen2.5:1.5b")["id"];post("pause",tenantId=t,id=e);json.dump([t,m,e],open("ids","w"))
t,m,e=json.load(open("ids"));s=post("state",tenantId=t);assert len(s["employees"])==1 and s["employees"][0]["id"]==e and s["employees"][0]["owner"]==m and s["employees"][0]["status"]=="paused";print("PASS",sys.argv[1],t,e,"paused")
if sys.argv[1]=="restored":
 post("resume",tenantId=t,id=e);assert post("inspect",tenantId=t,id=e)["status"]=="running";post("pause",tenantId=t,id=e);print("PASS restored worker resume and re-pause")
post("logout")' "$1"
}
im_check(){
 docker exec -i "$(docker ps -q --filter label=com.docker.compose.project="$DE_PROJECT" --filter label=com.docker.compose.service=server)" python3 -IB -c 'import json,os,sys,base64,hashlib,urllib.request as h
ids=json.load(sys.stdin);t,m,e=ids[:3];raw=bytes(range(256))*512

def call(op,**kw):
 req=h.Request("http://im:8080/"+op,json.dumps(dict(tenant=t,member=m,employee=e,**kw)).encode(),{"Content-Type":"application/json","Authorization":"Bearer "+os.environ["DE_INTERNAL_TOKEN"]});return json.load(h.urlopen(req,timeout=8))
if len(ids)==3:ids.append(call("send",text="冷备附件",file=dict(name="demo.bin",dataBase64=base64.b64encode(raw).decode()))["id"])
mid=ids[-1];rows=call("history")["rows"];assert len([r for r in rows if r["id"]==mid and r["body"]=="冷备附件" and r["files"]==["demo.bin"]])==1
assert base64.b64decode(call("download",mid=mid,index=0)["data"])==raw;print(json.dumps(ids))' <"$1"
}
recall(){
 local pin
 pin=$(awk -F '"' '$2=="server" {print $4}' images.json)
 export QA_FIXTURE
 QA_FIXTURE=$(docker run -d --pull never --network "${DE_PROJECT}_default" --network-alias host.docker.internal --label "qa.scope=$DE_PROJECT" --tmpfs /tmp:mode=1777 -v "$repo/qa/validation/node20:/qa:ro" --entrypoint python3 "$pin" -IB /qa/recall_fixture.py)
 printf '%s' "$pw" | python3 -IB "$repo/qa/validation/node20/recall_beta3.py" "$1"
 docker rm -fv "$QA_FIXTURE" >/dev/null
}
api seed
recall seed
im_check ids >ids-plus
worker(){ docker ps -q --filter label=com.docker.compose.project="$DE_PROJECT" --filter label=com.docker.compose.service=worker1; }
docker exec "$(worker)" python3 -IB -c 'from pathlib import Path;p=Path("/data/employee/files/cold-test.txt");p.open("x").write("qa-workspace")'
read -r tenant employee < <(python3 -IB -c 'import json; t,m,e=json.load(open("ids"));print(t,e)')
other(){ printf '%s' "$pw" | python3 -IB -c 'import json,sys,urllib.request as h
session=""
def post(op,**args):
 req=h.Request("http://127.0.0.1:29871/api/"+op,json.dumps(args).encode(),{"Content-Type":"application/json","Authorization":"Bearer "+session});return json.load(h.urlopen(req,timeout=30))
session=post("login",username="admin",password=sys.stdin.read())["session"];t,m,e=json.load(open("ids"))
if sys.argv[1]=="start":
 other=post("onboard",tenantId=t,name="Control",role="Assistant",owner=m,modelName="qwen2.5:1.5b")["id"];open("other","w").write(other)
other=open("other").read();assert post("inspect",tenantId=t,id=other)["status"]=="running";post("logout");print("PASS unaffected second employee",other)' "$1"; }
other start
# Roster changes are persisted before the snapshot.
peer=$(docker inspect -f '{{.Id}} {{.State.StartedAt}}' "${from}-worker2-1")
old=$(worker);file=$work/one.gpg
if bash "$tool" pack worker1 "$tenant" "$employee" "$file" "$work/backup.key";then exit 1;fi
docker stop -t 40 "$old" >/dev/null
if bash "$tool" pack worker1 "$tenant" wrong "$file" "$work/backup.key";then exit 1;fi
bash "$tool" pack worker1 "$tenant" "$employee" "$file" "$work/backup.key"
export DE_EMPLOYEE_SHA256=$(sha256sum "$file"|cut -d' ' -f1)
if bash "$tool" restore worker1 other "$employee" "$file" "$work/backup.key";then exit 1;fi
if bash "$tool" restore worker1 "$tenant" "$employee" "$file" "$work/wrong.key";then exit 1;fi
bash "$tool" restore worker1 "$tenant" "$employee" "$file" "$work/backup.key"
[[ $(worker) != "$old" && -z $(docker ps -aq --filter id="$old") ]]
[[ $(docker inspect -f '{{.Id}} {{.State.StartedAt}}' "${from}-worker2-1") == "$peer" ]]
other verify
im_check ids-plus >current;cmp ids-plus current
recall restored
docker exec "$(worker)" python3 -IB -c 'from pathlib import Path;assert Path("/data/employee/files/cold-test.txt").read_text()=="qa-workspace"'
echo 'PASS replaced only one employee; original IM, workspace, second instance retained'
ops=$(dirname "$tool")
mount(){ docker inspect -f '{{range .Mounts}}{{if eq .Destination "/data"}}{{.Name}}{{end}}{{end}}' "$(worker)"; }
active=$(mount)
docker exec "$(worker)" python3 -IB -c 'from pathlib import Path;Path("/data/employee/files/after-restore.txt").open("x").write("new-volume")'
bash "$ops/stack.sh" stop
bash "$ops/stack.sh" up
[[ $(mount) == "$active" ]];echo 'PASS restart retains replacement volume'
bash "$ops/stack.sh" stop
bash "$ops/cold.sh" pack "$from" "$work/latest.gpg" "$work/backup.key"
bash "$ops/cold.sh" restore "$to" "$work/latest.gpg" "$work/backup.key"
export DE_PROJECT=$to;bash "$ops/stack.sh" up
docker exec "$(worker)" python3 -IB -c 'from pathlib import Path;assert Path("/data/employee/files/after-restore.txt").read_text()=="new-volume";print("PASS full backup followed actual replacement mount")'
other verify
bash "$ops/stack.sh" stop
