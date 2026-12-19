#!/bin/bash
set -euo pipefail
umask 077
archive=$(realpath "$1");pin=$2
[[ $pin =~ ^[0-9a-f]{64}$ && $(sha256sum "$archive"|cut -d' ' -f1) == "$pin" ]]
work=$(mktemp -d /tmp/debeta2.XXXXXXXX);export DE_PROJECT=debeta2$(openssl rand -hex 6)
export DOCKER_CONFIG=${DOCKER_CONFIG:-$HOME/.docker} HOME=$work/home
mkdir "$HOME";cd "$work"
[[ -z $(docker ps -aq --filter label=com.docker.compose.project="$DE_PROJECT") ]]
cleanup(){
 set +e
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
bash stack.sh init
if bash stack.sh init >/dev/null 2>&1;then exit 1;fi
bash stack.sh up
password=$(openssl rand -hex 20);printf '%s\n' "$password" | bash stack.sh admin
check_api(){
 printf '%s' "$password" | python3 -IB -c 'import sys,urllib.request as h,json,os
p=sys.stdin.read();base="http://127.0.0.1:29771/api/";session=""
def post(op,**args):
 req=h.Request(base+op,json.dumps(args).encode(),{"Content-Type":"application/json","Authorization":"Bearer "+session});return json.load(h.urlopen(req,timeout=10))
session=post("login",username="admin",password=p)["session"]
if sys.argv[1]=="first":post("createTenant",name="OfflineQA")
rows=post("state")["tenants"];assert len(rows)==1 and rows[0]["name"]=="OfflineQA";print("PASS tenant readback",sys.argv[1],rows[0]["id"])
post("logout")
assert h.urlopen("http://127.0.0.1:29772/health").status==200
try:h.urlopen(h.Request("http://127.0.0.1:29772/sso/start",b"{\"client\":\"desktop\"}",{"Content-Type":"application/json"}))
except h.HTTPError as e:assert e.code==409
else:raise AssertionError("unexpected SSO")' "$1"
}
check_api first
bash stack.sh stop
bash stack.sh up
check_api restart
bash stack.sh status
bash stack.sh stop
echo 'PASS offline boot, login, persistence, SSO policy, stop'
