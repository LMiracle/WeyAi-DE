FROM weyai-de-lab-r1-release-server:local AS trust
FROM weyai-de16-worker:dev AS unpack
USER 0
COPY dist/dsh16/runtime.tar.gz /runtime.tar.gz
COPY de-client/runtime16/runtime16.py de-client/runtime16/runtime.lock.json /app/runtime16/
WORKDIR /app/runtime16
RUN ["/usr/bin/python3","-B","-c","from runtime16 import *; a=Path('/runtime.tar.gz'); validate(a,json.loads(Path('runtime.lock.json').read_text())); tarfile.open(a).extractall('/opt/dsh',filter='data')"]
FROM weyai-de16-worker:dev AS base
USER 0
COPY --from=unpack /opt/dsh /opt/dsh
COPY --chmod=755 dist/dsh16/linux/ /opt/dsh/node_modules/
COPY --chmod=755 dist/dsh16/linux/@deepseek-ai/node-addon-system-linux-x64/ /opt/dsh/native/system/packages/linux-x64/
COPY dist/dsh16/libatomic.so.1 /lib/x86_64-linux-gnu/libatomic.so.1
COPY de-client/runtime16/ /app/runtime16/
COPY dist/dsh16/pdf/pypdf-6.21.2-py3-none-any.whl /opt/pdf.whl
RUN ["/usr/bin/python3","-IB","-c","import hashlib,zipfile; p='/opt/pdf.whl'; assert hashlib.sha256(open(p,'rb').read()).hexdigest()=='1d44d1a3a200f25062adff0085b02040e4646431ac2ccac22e42679e91466084'; zipfile.ZipFile(p).extractall('/opt/sheet')"]
COPY dist/dsh16/memory/index.mjs dist/dsh16/memory/NOTICES.txt dist/dsh16/memory/LICENSE-MemOS.txt /opt/weyai-memory/
RUN ["/opt/dsh/node/bin/node","--input-type=module","-e","import {readFileSync} from 'node:fs';import {createHash} from 'node:crypto';const p='/opt/weyai-memory/index.mjs';if(createHash('sha256').update(readFileSync(p)).digest('hex')!=='570493ac7246b4c61c7c0135b1124161241a1cd42ee8f7b929e8db64f23b9453')throw Error('MEMORY_PIN');await import(p)"]
COPY --chmod=555 de-client/runtime16/isolated_bash16.py /opt/de-shell/bash
COPY qa/validation/v16/probe_runtime16.py /app/runtime16/
RUN ["/usr/bin/python3","-c","import os;os.symlink('.pnpm/zod@4.6.6/node_modules/zod','/opt/dsh/node_modules/zod');os.symlink('.pnpm/node-addon-native-custom-loader@0.1.10/node_modules/node-addon-native-custom-loader','/opt/dsh/node_modules/node-addon-native-custom-loader');os.mkdir('/bin');os.symlink('/opt/de-shell/bash','/bin/bash');[os.symlink('/opt/lines/busybox','/bin/'+k) for k in 'sh ls cat env awk sed grep sort uniq head tail wc cut find tr mkdir pwd touch whoami id date uname'.split()];open('/etc/passwd','w').write('worker:x:10001:10001:worker:/data:/bin/bash\\n')"]
USER 10001:10001
# Search resolves the packaged binary lazily; a successful SDK boot alone is insufficient.
RUN ["/opt/dsh/node/bin/node","--input-type=module","-e","import {execFileSync} from 'node:child_process'; import {resolveRgPath} from '/opt/dsh/packages/util/ripgrep/lib/index.js'; execFileSync(await resolveRgPath(),['--no-config','-F','linux-x64','/opt/dsh/runtime.json']);"]
COPY de-client/enterprise16/worker16.py de-client/enterprise16/knowledge26.py /app/de-client/enterprise16/
COPY de-client/resident/chat_voice.py de-client/resident/model_bridge.py de-client/resident/employee_identity.py /app/de-client/resident/
COPY de-client/resident/group_turn.py de-client/resident/turn_host.py de-client/resident/direct_peer.py /app/de-client/resident/
COPY de-client/resident/resident_capability.py /app/de-client/resident/
COPY de-client/group/addressing.mjs de-client/group/frozen-routing.mjs de-client/group/resident-route.mjs /app/de-client/group/
COPY de-server/tenant/grant16.mjs /app/
COPY de-server/tenant/signed_skill16.py de-server/tenant/skill16.mjs /app/runtime16/
ENV PYTHONPATH=/app/runtime16:/opt/sheet
COPY --from=trust /etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem /usr/lib/ssl/cert.pem
RUN ["/usr/bin/python3","-IB","-c","import ssl; c=ssl.create_default_context(); assert c.check_hostname and c.verify_mode==ssl.CERT_REQUIRED and c.cert_store_stats()['x509_ca']>0"]
FROM base AS probe
HEALTHCHECK NONE
ENTRYPOINT ["/usr/bin/python3","-B","/app/runtime16/probe_runtime16.py"]
FROM base AS worker
COPY --chmod=555 de-client/runtime16/skills-v2/sales-handoff/SKILL.md /opt/de-sales-v2/sales-handoff/SKILL.md
COPY --chmod=555 de-client/runtime16/skills/sales-handoff/SKILL.md /opt/de-skills/sales-handoff/SKILL.md
