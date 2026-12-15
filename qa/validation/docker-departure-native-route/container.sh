#!/bin/bash
# Entry point for a scratch container only. No network, no published ports or user data.
set -Eeuo pipefail
trap 'printf "@stage shell-line-%s %s\n" "$LINENO" "$?"' ERR
export PATH=/usr/bin:/bin LANG=C.UTF-8 LC_ALL=C.UTF-8
umask 077
cd /work
install -d -m 0755 /work/{app,pgsock,wire}
install -d -m 0700 -o 11003 -g 11003 /work/lane
install -d -m 0700 -o 11001 -g 11001 /work/{pg,redis}
node --input-type=module -e 'import {cpSync,chmodSync,readdirSync} from "node:fs"; cpSync("/app/","/work/app/",{recursive:true}); function fix(dir) { chmodSync(dir,0o755); for(const f of readdirSync(dir,{withFileTypes:true})) { const p=dir+"/"+f.name; if(f.isDirectory())fix(p); else if(f.isFile())chmodSync(p,f.name==="esbuild"?0o755:0o644) } } fix("/work/app"); const hosts=process.env.DE_QA_NATIVE_INSPECT_ONLY==="1"?{}:{"host.ts":"","scenario.ts":""}; for (const [name,dir] of Object.entries({...hosts,"router.ts":"server/src/api/","employee-targeted-pair.ts":"server/src/api/","native-retirement.ts":"server/src/api/","registry.ts":"server/src/agents/computer/"})) {const dest="/work/app/"+dir+(["host.ts","scenario.ts"].includes(name)?name.replace(/\.ts$/,".mts"):name); cpSync("/input/"+name,dest); chmodSync(dest,0o644)}'
chmod 1777 /work/wire
printf '%s\n' "@stage copy-overlay 0"
pg=/usr/lib/postgresql/16/bin
im=(setpriv --reuid=11001 --regid=11001 --clear-groups --no-new-privs)
"${im[@]}" "$pg/initdb" -D /work/pg -U im --auth-local=peer --auth-host=scram-sha-256 --encoding=UTF8 --no-locale >/dev/null
printf '%s\n' 'local all im peer' 'local all all scram-sha-256' > /work/pg/pg_hba.conf
node -e 'const fs=require("node:fs");for(const path of ["/work/pgsock","/work/pg/pg_hba.conf"])fs.chownSync(path,11001,11001);fs.copyFileSync("/input/pair.sql","/work/app/pair.sql");fs.chmodSync("/work/app/pair.sql",0o644)'
"${im[@]}" "$pg/postgres" -D /work/pg -h '' -k /work/pgsock -c unix_socket_permissions=0777 -c log_min_messages=panic &
"${im[@]}" redis-server --port 0 --unixsocket /work/wire/redis.sock --unixsocketperm 777 --dir /work/redis --save '' --loglevel warning &
for ((i=0;i<100;i++)); do
    if "$pg/pg_isready" -q -h /work/pgsock -U im && [[ $(redis-cli -s /work/wire/redis.sock ping 2>/dev/null) = PONG ]]; then break; fi
    sleep .1
done
"${im[@]}" "$pg/psql" -Xq -h /work/pgsock -U im -d postgres -v ON_ERROR_STOP=1 -c 'CREATE DATABASE native_retirement_test'
printf '%s\n' "@stage postgres-and-redis 0"
cd /work/app
if [[ ${DE_QA_NATIVE_INSPECT_ONLY:-0} == 1 ]]; then
  # Separately staged QA files; do not enter scenario.mts (rotation writes).
  install -m 0644 /input/native-host.ts /work/app/native-host.mts
  install -m 0644 /input/native-scene.ts /work/app/native-scene.mts
  install -m 0644 /input/native-seed.ts /work/app/native-seed.mts
  exec /usr/bin/env -i PATH=/usr/bin:/bin HOME=/work TMPDIR=/tmp LANG=C.UTF-8 NODE_ENV=test \
    TSX_DISABLE_CACHE=1 OPENAI_API_KEY=OFFLINE_FIXTURE_ONLY OPENAI_BASE_URL=http://127.0.0.1:18444/v1 DOTENV_CONFIG_PATH=/dev/null \
    REDIS_URL=/work/wire/redis.sock node --import tsx --input-type=module -e 'await import("./native-scene.mts")'
fi
exec /usr/bin/env -i PATH=/usr/bin:/bin HOME=/work TMPDIR=/tmp LANG=C.UTF-8 NODE_ENV=production \
  DE_QA_FENCE_LOSS_ONLY="${DE_QA_FENCE_LOSS_ONLY:-0}" TSX_DISABLE_CACHE=1 OPENAI_API_KEY=OFFLINE_FIXTURE_ONLY OPENAI_BASE_URL=http://127.0.0.1:9/v1 DOTENV_CONFIG_PATH=/dev/null \
  REDIS_URL=/work/wire/redis.sock node --import tsx --input-type=module -e 'await import("./scenario.mts")'
