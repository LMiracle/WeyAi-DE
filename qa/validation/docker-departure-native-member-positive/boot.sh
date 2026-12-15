#!/bin/bash
set -euo pipefail
umask 077
cd /work
/usr/bin/node -e 'const f=require("node:fs"),p=require("node:path"); f.cpSync("/app","/work/app",{recursive:true}); for (const n of ["listener.mjs","mount-native.mts","child.mts","positive.mts"])f.copyFileSync("/input/"+n,"/work/app/"+n);for(const s of f.readdirSync("/work/app/node_modules",{recursive:true}))if(p.basename(s)==="esbuild"&&f.statSync("/work/app/node_modules/"+s).isFile())f.chmodSync("/work/app/node_modules/"+s,0o700);f.mkdirSync("/work/pgsock",{mode:0o700})'
pg=/usr/lib/postgresql/16/bin
"$pg/initdb" -D /work/pg -U im --auth-local=peer --auth-host=reject --encoding=UTF8 --no-locale >/dev/null
printf '%s\n' 'local all im peer' 'local all all scram-sha-256' > /work/pg/pg_hba.conf
"$pg/postgres" -D /work/pg -h '' -k /work/pgsock -c unix_socket_permissions=0700 -c max_connections=24 -c shared_buffers=8MB -c log_statement=none -c log_min_error_statement=panic >/work/pg-log 2>&1 &
pgpid=$!
finish(){ if kill -0 "$pgpid" 2>/dev/null; then kill -TERM "$pgpid"; fi; wait "$pgpid"; }
trap finish EXIT
for ((i=0;i<100;i++));do if "$pg/pg_isready" -q -h /work/pgsock -U im; then break; fi; sleep .1;done
"$pg/psql" -Xq -h /work/pgsock -U im -d postgres -v ON_ERROR_STOP=1 -c 'CREATE DATABASE qa_member_test'
cd /work/app
/usr/bin/env -i PATH=/usr/bin:/bin HOME=/work TMPDIR=/tmp LANG=C.UTF-8 NODE_ENV=test CUMORA_RUNTIME_CLIENT=http TSX_DISABLE_CACHE=1 DOTENV_CONFIG_PATH=/dev/null OPENAI_API_KEY=NONBILLABLE_FIXTURE OPENAI_BASE_URL=http://127.0.0.1:1/v1 REDIS_URL=redis://127.0.0.1:1 node --import tsx ./positive.mts "$1"
