#!/usr/bin/env bash
# From repository root. Disposable embedded PG + Redis, no network or host ports.
set -euo pipefail
root=$(pwd -W 2>/dev/null || pwd)
export MSYS_NO_PATHCONV=1
args=(--rm --pull never --network none --tmpfs /state:rw,size=512m -e DE_INTERNAL_TOKEN=qa-internal -e DE_IM_SIGNING_KEY=qa-only-012345678901234567890123456789
  -v "$root/de-im/enterprise16/main.mjs:/app/main.mjs:ro"
  -v "$root/de-im/enterprise16/service-scope.mjs:/app/service-scope.mjs:ro"
  -v "$root/qa/validation/im-client/native-member.mjs:/app/qa.mjs:ro")
if [[ -f de-im/enterprise16/member-api.mjs ]]; then args+=(-v "$root/de-im/enterprise16/member-api.mjs:/app/member-api.mjs:ro"); fi
for mode in readonly write; do
  mounts=()
  if [[ $mode == readonly ]]; then mounts+=(-v "$root/qa/validation/im-client/native-member.mjs:/app/member-readonly:ro"); fi
  docker run "${args[@]}" "${mounts[@]}" --entrypoint /bin/bash "${DE_NATIVE_IMAGE:-weyai-de16-im:native20}" -c '
    /bin/bash /launch.sh & pid=$!
    trap "kill -TERM $pid; wait $pid" EXIT
    node /app/qa.mjs "$1"' test "$mode"
done
