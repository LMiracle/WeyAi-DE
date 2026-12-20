#!/usr/bin/env bash
# From a verified fixed RC kit directory, with DE-Server and every writer stopped.
set -euo pipefail
umask 077
[[ $# == 4 ]] || { echo 'usage: transition.sh pack|upgrade|rollback PROJECT ARCHIVE KEY' >&2;exit 2; }
action=$1;project=$2;archive=$3;key=$4
[[ $project =~ ^derc[23][a-z0-9]{2,24}$ && $archive == /* && $key == /* ]] || exit 2
rc2=4c71dadc7565f08f4c4adb0845efc3fc92b4ccd8d158db812c7ffd56595be06c
rc3=0e4d47864053effb90e2916c0bf0f44ebdcab3cc401dbff0b60e815f40c399ff
release=$(sha256sum SHA256SUMS | cut -d' ' -f1)
case "$action:${project:0:5}:$release" in
 "pack:derc2:$rc2"|"pack:derc3:$rc3") ;;
 "upgrade:derc3:$rc3") release=$rc2;;
 "rollback:derc2:$rc2") release=$rc3;;
 *) echo UNSUPPORTED_TRANSITION >&2;exit 2;;
esac
[[ -f $key && ! -L $key && $(stat -c %u:%a:%h "$key") == "$(id -u):600:1" && $(wc -l <"$key") == 1 ]] && grep -Eq '^[a-f0-9]{64}$' "$key" || exit 3
[[ ! -L $archive && $archive != "$key" ]] || exit 3
if [[ $action != pack ]];then
 [[ ${DE_SNAPSHOT_SHA256:-} =~ ^[a-f0-9]{64}$ && -f $archive ]] || { echo 'SNAPSHOT_DIGEST_REQUIRED' >&2;exit 3; }
 [[ $(sha256sum "$archive" | cut -d' ' -f1) == "$DE_SNAPSHOT_SHA256" ]] || { echo 'SNAPSHOT_DIGEST_MISMATCH' >&2;exit 3; }
fi
codec=$(realpath "$(dirname "$0")/../beta3/volume.py")
sha256sum -c --quiet SHA256SUMS
state=$HOME/.local/state/weyai-de/$project
image=$(awk -F '"' '$2=="server" {print $4}' images.json)
[[ $image =~ ^sha256:[0-9a-f]{64}$ && $(docker image inspect -f '{{.Id}}' "$image") == "$image" ]] || exit 4
roles=(server im worker1 worker2 wrap)
work=$(mktemp -d /tmp/de-cold.XXXXXXXX)
trap 'rm -rf -- "$work"' EXIT
private(){ [[ -f $1 && ! -L $1 && $(stat -c %u:%a:%h "$1") == "$(id -u):600:1" ]]; }
credentials(){
 private "$1" && [[ $(wc -l <"$1") == 5 ]] || return 1
 local name
 for name in DE_INTERNAL_TOKEN DE_BOOTSTRAP_TOKEN DE_IM_SIGNING_KEY;do [[ $(grep -Ec "^$name=[0-9a-f]{64}$" "$1") == 1 ]] || return 1;done
 for name in DE_SERVER_PORT DE_MEMBER_PORT;do [[ $(grep -Ec "^$name=[1-9][0-9]{3,4}$" "$1") == 1 ]] || return 1;done
}
args=(--rm --pull never --user 0 --network none --read-only --security-opt no-new-privileges -v "$codec:/codec.py:ro" --entrypoint python3 -e RELEASE="$release")
mounts=()
if [[ $action == pack ]];then
 [[ -f $state/mode && ! -L $state/mode && $(cat "$state/mode") == fixed && ! -e $state/node-id ]] || { echo FIXED_ONLY >&2;exit 5; }
 exec 9>"$state/operation.lock";flock -n 9 || exit 7
 [[ ! -e $archive ]] && credentials "$state/credentials" || exit 5
 for role in "${roles[@]}";do
  vol=${project}_$role
  if [[ $role == worker* ]];then
   worker=$(docker ps -aq --filter label=com.docker.compose.project="$project" --filter label=com.docker.compose.service="$role")
   [[ $worker =~ ^[0-9a-f]{12,64}$ ]] || exit 6
   vol=$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/data"}}{{.Name}}{{end}}{{end}}' "$worker")
   [[ $vol == "${project}_${role}" || $vol =~ ^${project}_${role}_r[a-f0-9]{16}$ ]] || exit 6
  fi
  if [[ $vol =~ ^${project}_worker[12]_r[a-f0-9]{16}$ ]];then
   [[ $(docker volume inspect -f '{{index .Labels "de.owner"}}:{{index .Labels "de.replacement"}}' "$vol") == "$project:${vol##*_r}" ]] || exit 6
   echo "verified current $role volume: $vol" >&2
  elif [[ $role == wrap ]];then
   [[ $(docker volume inspect -f '{{index .Labels "de.owner"}}' "$vol") == "$project" ]] || exit 6
  else
   [[ $(docker volume inspect -f '{{index .Labels "com.docker.compose.project"}}:{{index .Labels "com.docker.compose.volume"}}' "$vol") == "$project:$role" ]] || exit 6
  fi
  active=$(docker ps -q --filter volume="$vol");[[ -z $active ]] || { echo 'ACTIVE_VOLUME' >&2;exit 6; }
  mounts+=(-v "$vol:/stack/$role:ro")
 done
 for role in server member im worker1 worker2;do
  cid=$(docker ps -aq --filter label=com.docker.compose.project="$project" --filter label=com.docker.compose.service="$role")
  [[ $cid =~ ^[0-9a-f]{12,64}$ ]] || exit 6
  name=$role;[[ $name != worker* ]] || name=worker
  pin=$(awk -F '"' -v k="$name" '$2==k {print $4}' images.json)
  [[ $(docker inspect -f '{{.State.Status}}:{{.Image}}' "$cid") == "exited:$pin" ]] || exit 6
 done
 docker run "${args[@]}" "${mounts[@]}" -e SOURCE="$project" "$image" -IB /codec.py pack >"$work/volumes.tar"
 cp "$state/credentials" "$work/credentials"
 tar -C "$work" -cf - credentials volumes.tar | gpg --batch --no-symkey-cache --pinentry-mode loopback --passphrase-file "$key" --cipher-algo AES256 --force-mdc --symmetric -o "$work/sealed"
 (set -o noclobber;cat "$work/sealed" >"$archive")
 sha256sum "$archive"
else
 [[ ! -e $state && ! -L $state && -f $archive ]] || { echo 'TARGET_EXISTS' >&2;exit 7; }
 volumes=$(docker volume ls -q);containers=$(docker ps -aq --filter label=com.docker.compose.project="$project")
 if [[ -n $containers ]] || grep -q "^${project}_" <<<"$volumes";then echo 'TARGET_EXISTS' >&2;exit 7;fi
 gpg --batch --no-symkey-cache --pinentry-mode loopback --passphrase-file "$key" --status-fd 3 --decrypt -o "$work/archive.tar" "$archive" 3>"$work/status"
 grep -q '^\[GNUPG:\] GOODMDC' "$work/status" || exit 8
 [[ $(tar -tf "$work/archive.tar") == $'credentials\nvolumes.tar' ]] || exit 8
 for name in credentials volumes.tar;do tar -xOf "$work/archive.tar" "$name" >"$work/$name";done
 credentials "$work/credentials" || exit 8
 docker run -i "${args[@]}" -e TARGET="$project" "$image" -IB /codec.py check <"$work/volumes.tar"
 marker=$(openssl rand -hex 16)
 for role in "${roles[@]}";do
  vol=${project}_$role
  labels=(--label "de.restore=$marker")
  if [[ $role == wrap ]];then labels+=(--label "de.owner=$project");else labels+=(--label "com.docker.compose.project=$project" --label "com.docker.compose.volume=$role");fi
  docker volume create "${labels[@]}" "$vol" >/dev/null
  [[ $(docker volume inspect -f '{{index .Labels "de.restore"}}' "$vol") == "$marker" ]] || exit 9
  mounts+=(-v "$vol:/stack/$role")
 done
 docker run -i "${args[@]}" "${mounts[@]}" -e TARGET="$project" "$image" -IB /codec.py restore <"$work/volumes.tar"
 mkdir -p "$(dirname "$state")";mkdir -m 700 "$state";install -m 600 "$work/credentials" "$state/credentials"
 printf 'fixed\n' >"$state/mode"
 echo "Restored $project; keep the source stopped. Validate ports before starting."
fi