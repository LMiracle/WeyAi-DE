#!/usr/bin/env bash
set -euo pipefail
umask 077
zip=$(realpath "$1");newzip=$(realpath "$2")
pin=25facba33108b31c644ae6e68cc6ec302a7649627e5af88623b1aa99bb83e03a
[[ $(sha256sum "$newzip"|cut -d' ' -f1) == 7b73122027d7ff6afe9aeaab130d234245b4d50834e8a8792f9b2b15c060f0e5 ]]
[[ $pin =~ ^[0-9a-f]{64}$ && $(sha256sum "$zip"|cut -d' ' -f1) == "$pin" ]]
repo=$(cd "$(dirname "$0")/../../.." && pwd);tool=$repo/deploy/enterprise20/rc3/transition.sh
test -f "$tool" || { echo 'missing cold backup command';exit 1; }
work=$(mktemp -d /tmp/debeta3.XXXXXXXX);from=derc2$(openssl rand -hex 6);to=derc3$(openssl rand -hex 6)
back=derc2$(openssl rand -hex 6)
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
unzip -q "$zip" -d old;unzip -q "$newzip" -d new;cd old;export DE_PROJECT=$from DE_SERVER_PORT=29871 DE_MEMBER_PORT=29872
bash stack.sh init;bash stack.sh up
pw=$(openssl rand -hex 20);printf '%s\n' "$pw"|bash stack.sh admin
openssl rand -hex 32 >"$work/backup.key";openssl rand -hex 32 >"$work/wrong.key"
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
if bash "$tool" pack "$from" "$work/archive.gpg" "$work/backup.key";then exit 1;fi
bash stack.sh stop
receipt=$(bash "$tool" pack "$from" "$work/archive.gpg" "$work/backup.key")
export DE_SNAPSHOT_SHA256=${receipt%% *}
mv ids baseline ids-plus "$work/new/";cd "$work/new"
if bash "$tool" upgrade "$to" "$work/archive.gpg" "$work/wrong.key";then exit 1;fi
cp "$work/archive.gpg" "$work/broken.gpg";truncate -s -42 "$work/broken.gpg"
if bash "$tool" upgrade "$to" "$work/broken.gpg" "$work/backup.key";then exit 1;fi
[[ -z $(docker volume ls -q --filter name="$to") ]];echo 'PASS wrong key and corrupt archive created no target volumes'
bash "$tool" upgrade "$to" "$work/archive.gpg" "$work/backup.key"
if bash "$tool" upgrade "$to" "$work/archive.gpg" "$work/backup.key";then exit 1;fi
export DE_PROJECT=$to
bash stack.sh up
im_check ids-plus >recovered
cmp ids-plus recovered;echo 'PASS same IM message id and exact binary attachment'
api restored
 recall upgrade
 docker exec "$(worker)" python3 -IB -c 'from pathlib import Path;Path("/data/employee/files/rc3-only.txt").open("x").write("written-after-upgrade")'
 im_check ids >latest-message
 ! cmp -s ids-plus latest-message || exit 1
 bash stack.sh stop
 receipt=$(bash "$tool" pack "$to" "$work/latest.gpg" "$work/backup.key")
 export DE_SNAPSHOT_SHA256=${receipt%% *}
 [[ $DE_SNAPSHOT_SHA256 =~ ^[a-f0-9]{64}$ ]]
 mv ids post-upgrade latest-message "$work/old/";cd "$work/old"
 if DE_SNAPSHOT_SHA256=$(sha256sum "$work/archive.gpg" | cut -d' ' -f1) bash "$tool" rollback "$back" "$work/archive.gpg" "$work/backup.key" 2>incompatible.log;then exit 1;fi
 grep -q 'invalid volume set' incompatible.log || exit 1
 echo 'PASS incompatible source version rejected even with matching digest'
 if bash "$tool" rollback "$back" "$work/archive.gpg" "$work/backup.key";then exit 1;fi
 [[ -z $(docker volume ls -q --filter name="$back") ]];echo 'PASS stale pre-upgrade snapshot refused'
 bash "$tool" rollback "$back" "$work/latest.gpg" "$work/backup.key"
 export DE_PROJECT=$back;bash stack.sh up
 im_check latest-message >latest-read;cmp latest-message latest-read
 docker exec "$(worker)" python3 -IB -c 'from pathlib import Path;assert Path("/data/employee/files/rc3-only.txt").read_text()=="written-after-upgrade";print("PASS latest file and attachment after rollback")'
 recall rollback
 echo "PASS RC.2 R4 -> RC.3 -> RC.2 R4 with new data $from $to $back"

docker exec "$(worker)" python3 -IB -c 'from pathlib import Path;assert Path("/data/employee/files/cold-test.txt").read_text()=="qa-workspace";print("PASS workspace readback")'
bash stack.sh stop;echo "PASS independent cold restore $from -> $to"