#!/bin/bash
# Disposable dynamic control-only upgrade. Never run against a customer deployment.
set -euo pipefail
umask 077
project=${DE_PROJECT:?};root=${RC_QA_ROOT:?}
[[ $root =~ ^/tmp/derc2\.[a-zA-Z0-9]{8}$ && $PWD == "$root" && $HOME == "$root/home" && $project =~ ^derc2[a-f0-9]{12}$ ]] || exit 2
state=$HOME/.local/state/weyai-de/$project
[[ $(cat "$state/mode") == dynamic && $(stat -c %a "$state/credentials") == 600 ]] || exit 2
exec 9>"$state/operation.lock";flock -n 9 || exit 7
case ${1:-} in
 bootstrap) [[ ${RC_QA_GRANTS:-} == yes ]];source_dir=$root;target=$root;binary=de-node-rc2;;
 upgrade) source_dir=$root;target=$root/next;binary=de-node-rc3;;
 rollback) source_dir=$root/next;target=$root;binary=de-node-rc2;;
 *)exit 2;;
esac
[[ $(sha256sum SHA256SUMS|cut -d' ' -f1) == 4c71dadc7565f08f4c4adb0845efc3fc92b4ccd8d158db812c7ffd56595be06c ]]
[[ $(sha256sum next/SHA256SUMS|cut -d' ' -f1) == 0e4d47864053effb90e2916c0bf0f44ebdcab3cc401dbff0b60e815f40c399ff ]]
(cd "$target";sha256sum --quiet -c SHA256SUMS)
pin(){ awk -F '"' -v k="$2" '$2==k{print $4}' "$1/images.json"; }
export DE_WRAP_VOLUME=${project}_wrap COMPOSE_DISABLE_ENV_FILE=1 DE_SLOTS=''
export DE_NODE_NETWORK=${project}_managed DE_NODE_HOME=$state DE_NODE_BIN=$target/bin DE_NODE_WRAP_VOLUME=${project}_nodewrap DE_NODE_WRAP_DIR=/node-keys
unset COMPOSE_PROFILES COMPOSE_FILE
while IFS='=' read -r k value;do
 case $k in
 DE_BOOTSTRAP_TOKEN|DE_INTERNAL_TOKEN|DE_IM_SIGNING_KEY) [[ $value =~ ^[0-9a-f]{64}$ ]] || exit 3;;
 DE_SERVER_PORT|DE_MEMBER_PORT) [[ $value =~ ^[1-9][0-9]{3,4}$ ]] || exit 3;;
 *)exit 3;;
 esac
 export "$k=$value"
done <"$state/credentials"
previous_worker=$(pin "$root" worker);next_worker=$previous_worker
if [[ ${RC_QA_WORKER:-} == yes ]];then previous_worker=$(pin "$source_dir" worker);next_worker=$(pin "$target" worker);fi
printf 'services:\n  server:\n    environment:\n      DE_NODE_PUBLIC_KEYS: /control/recipients\n      DE_NODE_IMAGE: %s\n' "$next_worker" >"$root/compat.yaml"
compose(){ docker compose --env-file /dev/null -p "$project" -f "$target/compose.yaml" -f "$target/managed.yaml" -f "$root/compat.yaml" --profile managed "$@"; }
for role in server node;do
 cid=$(compose ps -q "$role");[[ -n $cid && $(docker inspect -f '{{.Image}}' "$cid") == "$(pin "$source_dir" server)" ]] || exit 4
done
[[ $(pin "$root" im) == "$(pin "$root/next" im)" && $(pin "$root" member) == "$(pin "$root/next" member)" ]]
if [[ $1 == bootstrap ]];then
 compose up --pull never --no-deps -d --wait --wait-timeout 90 server
 exit
fi
# Reject unsupported, pending or divergent policy before the first stop.
if [[ $1 == rollback && ${RC_QA_WORKER:-} == yes ]];then
 nid=$(cat "$state/node-id");[[ $nid =~ ^[a-f0-9]{32}$ ]]
 worker=$(docker ps -q --no-trunc --filter "label=de.node=$nid");[[ $worker =~ ^[a-f0-9]{64}$ ]]
 revision=$(docker exec "$worker" python3 -IB -c 'import json,sys
v=json.load(open("/data/control.json"));assert v["status"]=="paused"
if v.get("kbPolicy") is not None:sys.exit(24)
print(v.get("kbRevision",0),v.get("keyRevision",0),v["boot"]["employee"])') || { echo KB_OR_WORKER_NOT_READY >&2;exit 24; }
 docker exec "$(compose ps -q server)" python3 -IB -c 'import sqlite3,json,sys
kb,key,e=sys.argv[1].split();db=sqlite3.connect("file:/data/fleet.sqlite?mode=ro",uri=True)
r=db.execute("SELECT kbpolicy,kbrev,keyrev,container FROM placements20 WHERE employee=? AND node=? AND stage=?",(e,sys.argv[2],"paused")).fetchone()
assert r and json.loads(r[0] or "null") is None and r[1:]==(int(kb),int(key),sys.argv[3])
assert not db.execute("SELECT 1 FROM lifecycle24").fetchone()' "$revision" "$nid" "$worker" || exit 25
fi
count=1
if [[ ${RC_QA_BATCH:-} == yes ]];then [[ $1 == upgrade && ${RC_QA_WORKER:-} == yes && -z ${RC_QA_GRANTS:-} ]] || exit 2;count=2;fi
compose stop node server
# Database is read only during admission. No queued work or unknown assignment may cross versions.
docker run --rm --pull never --network none --read-only -v "${project}_server:/data:ro" --entrypoint python3 "$(pin "$source_dir" server)" -IB -c 'import sqlite3,sys
node,image,count=sys.argv[1:];count=int(count)
def db(name):return sqlite3.connect("file:/data/"+name+".sqlite?mode=ro&immutable=1",uri=True)
o=db("org");f=db("fleet")
assert not o.execute("select 1 from nodetasks20 where status in (?,?)",("pending","blocked")).fetchone()
assert not f.execute("select 1 from lifecycle24").fetchone()
assert not f.execute("select 1 from migrations23").fetchone()
assert f.execute("select count(*) from slots").fetchone()[0]==count
assert f.execute("select count(*) from slots where status=?",("paused",)).fetchone()[0]==count
assert o.execute("select tenant,employee,node,assignment from node_assignments20 where node=? and image=? order by employee",(node,image)).fetchall()==f.execute("select tenant,employee,node,assignment from placements20 where stage=? order by employee",("paused",)).fetchall()!=[]
print("PASS quiescent ledger and pinned placement")' "$(cat "$state/node-id")" "$previous_worker" "$count"
if [[ ${RC_QA_WORKER:-} == yes ]];then
 python3 -IB "$(dirname "$0")/rc_worker_fixture.py" "$previous_worker" "$next_worker" "$(pin "$target" server)" || {
   code=$?
   [[ $code == 42 && $count == 2 ]] || exit "$code"
   # Only a fully verified compensation may resume the original control plane.
   target=$source_dir;export DE_NODE_BIN=$target/bin
   compose_original(){ docker compose --env-file /dev/null -p "$project" -f "$target/compose.yaml" -f "$target/managed.yaml" --profile managed "$@"; }
   compose_original up -d --pull never --no-deps --wait --wait-timeout 90 server
   compose_original up -d --pull never --no-deps node
   exit 42
 }
fi
compose up -d --pull never --no-deps --wait --wait-timeout 90 server
compose up -d --pull never --no-deps node
for role in server node;do
 cid=$(compose ps -q "$role");[[ -n $cid && $(docker inspect -f '{{.Image}}' "$cid") == "$(pin "$target" server)" ]] || exit 5
done
[[ $(docker exec "$(compose ps -q node)" python3 -IB -c 'import hashlib;print(hashlib.sha256(open("/node","rb").read()).hexdigest())') == "$(sha256sum "$target/bin/$binary"|cut -d' ' -f1)" ]]
echo "PASS $1 control image and node binary"
