#!/usr/bin/env bash
# Verified beta.2 same-engine fixed-seat replacement. No changes to IM or other workers.
set -euo pipefail
umask 077
[[ $# == 6 ]] || exit 2
op=$1;export ROLE=$2 TENANT=$3 EMPLOYEE=$4 PROJECT=${DE_PROJECT:?};archive=$5;key=$6
[[ $op == pack || $op == restore ]] && [[ $PROJECT =~ ^debeta2[a-z0-9]{2,24}$ && $ROLE =~ ^worker[12]$ && $TENANT =~ ^[a-zA-Z0-9_-]{1,80}$ && $EMPLOYEE =~ ^e[a-f0-9]{20}$ ]] || exit 2
[[ $archive == /* && ! -L $archive && $key == /* && $key != "$archive" && -f $key && ! -L $key && $(stat -c %u:%a:%h "$key") == "$(id -u):600:1" && $(wc -l <"$key") == 1 ]] && grep -Eq '^[0-9a-f]{64}$' "$key" || exit 3
sha256sum --quiet -c SHA256SUMS
release=$(sha256sum SHA256SUMS|cut -d' ' -f1);source "$(dirname "$0")/compat.sh"
codec=$(realpath "$(dirname "$0")/employee.py")
state=$HOME/.local/state/weyai-de/$PROJECT
[[ $(stat -c %u:%a "$state/credentials") == "$(id -u):600" && ! -L $state/credentials ]] || exit 4
exec 9>"$state/employee.lock";flock -n 9 || exit 4
export DE_WRAP_VOLUME=${PROJECT}_wrap COMPOSE_DISABLE_ENV_FILE=1
unset DE_MODEL_URL DE_LOCAL_MODELS DE_BOOTSTRAP_TOKEN DE_INTERNAL_TOKEN DE_IM_SIGNING_KEY DE_SERVER_PORT DE_MEMBER_PORT
while IFS='=' read -r k v;do
 case "$k" in
 DE_BOOTSTRAP_TOKEN|DE_INTERNAL_TOKEN|DE_IM_SIGNING_KEY) [[ $v =~ ^[a-f0-9]{64}$ ]] || exit 4;;
 DE_MEMBER_PORT|DE_SERVER_PORT) [[ $v =~ ^[1-9][0-9]{3,4}$ ]] || exit 4;;
 *)exit 4;;esac
 export "$k=$v"
done <"$state/credentials"
image=$(awk -F '"' '$2=="server" {print $4}' images.json)
export WORKER_IMAGE=$(awk -F '"' '$2=="worker" {print $4}' images.json)
service(){ docker ps -aq --no-trunc --filter "label=com.docker.compose.project=$PROJECT" --filter "label=com.docker.compose.service=$1"; }
old=$(service "$ROLE");server=$(service server)
[[ $old =~ ^[0-9a-f]{64}$ && $server =~ ^[0-9a-f]{64}$ && $(docker inspect -f '{{.Image}}' "$server") == "$image" ]] || exit 4
src=$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/data"}}{{.Name}}{{end}}{{end}}' "$old")
[[ $src == "${PROJECT}_${ROLE}" || $src =~ ^${PROJECT}_${ROLE}_r[a-f0-9]{16}$ ]] || exit 4
[[ $(docker volume inspect -f '{{index .Labels "de.owner"}}' "$DE_WRAP_VOLUME") == "$PROJECT" ]] || exit 4
fence(){
 [[ $(service "$ROLE") == "$old" && $(docker inspect -f '{{.State.Status}}:{{.Image}}' "$old") == "exited:$WORKER_IMAGE" ]] || { echo 'SOURCE_NOT_STOPPED' >&2;exit 5; }
 active=$(docker ps -q --filter volume="$src");[[ -z $active ]] || exit 5
 docker exec -e TENANT -e EMPLOYEE -e ROLE "$server" python3 -IB -c 'import os,sqlite3,sys;d=sqlite3.connect("file:/data/fleet.sqlite?mode=ro",uri=True);row=d.execute("select status,url from slots where tenant=? and id=?",(os.environ["TENANT"],os.environ["EMPLOYEE"])).fetchone();sys.exit(0 if row==("paused","http://"+os.environ["ROLE"]+":8080") else "SLOT_NOT_PAUSED_OR_MISMATCH")'
}
fence
args=(--rm --network none --read-only --pull never --user 0 --security-opt no-new-privileges -e TENANT -e EMPLOYEE -e PROJECT -e ROLE -e WORKER_IMAGE -v "$src:/original:ro" -v "$DE_WRAP_VOLUME:/wrap:ro" -v "$codec:/employee.py:ro" --entrypoint python3)
work=$(mktemp -d /tmp/de-employee.XXXXXXXX);trap 'rm -rf -- "$work"' EXIT
if [[ $op == pack ]];then
 [[ ! -e $archive ]] || exit 5
 docker run "${args[@]}" "$image" -IB /employee.py pack | gpg --batch --no-symkey-cache --pinentry-mode loopback --passphrase-file "$key" --cipher-algo AES256 --force-mdc --symmetric -o "$work/sealed"
 fence
 (set -o noclobber;cat "$work/sealed" >"$archive");sha256sum "$archive";exit
fi
[[ ${DE_EMPLOYEE_SHA256:?} =~ ^[a-f0-9]{64}$ && $(sha256sum "$archive"|cut -d' ' -f1) == "$DE_EMPLOYEE_SHA256" ]] || exit 6
gpg --batch --no-symkey-cache --pinentry-mode loopback --passphrase-file "$key" --status-fd 3 --decrypt -o "$work/plain" "$archive" 3>"$work/status"
grep -q '^\[GNUPG:\] GOODMDC' "$work/status" || exit 6
id=$(openssl rand -hex 8);dest=${PROJECT}_${ROLE}_r$id
[[ -z $(docker volume ls -q --filter name="^$dest$") ]] || exit 7
docker volume create --label "de.owner=$PROJECT" --label "de.replacement=$id" "$dest" >/dev/null
[[ $(docker volume inspect -f '{{index .Labels "de.replacement"}}' "$dest") == "$id" ]] || exit 7
docker run -i "${args[@]}" -v "$dest:/restored" "$image" -IB /employee.py restore <"$work/plain"
fence
# Persist the mapping in a new overlay. Never run the old stack launcher after replacement.
overlay=$state/$ROLE.yaml
printf 'services:\n  %s:\n    volumes: ["%s_restore:/data"]\nvolumes:\n  %s_restore: {external: true, name: "%s"}\n' "$ROLE" "$ROLE" "$ROLE" "$dest" >"$state/$ROLE.$id.pending"
compose=(docker compose --env-file /dev/null -p "$PROJECT" -f compose.yaml -f "$state/$ROLE.$id.pending")
"${compose[@]}" config --quiet
fence
"${compose[@]}" up -d --no-deps --force-recreate --pull never --wait --wait-timeout 90 "$ROLE"
new=$(service "$ROLE");[[ $new != "$old" && $(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/data"}}{{.Name}}{{end}}{{end}}' "$new") == "$dest" ]] || exit 8
[[ -z $(docker ps -aq --filter volume="$src") ]] || exit 8
mv "$state/$ROLE.$id.pending" "$overlay"
echo "PASS replaced $ROLE paused; retained source $src; active $dest; overlay $overlay"
