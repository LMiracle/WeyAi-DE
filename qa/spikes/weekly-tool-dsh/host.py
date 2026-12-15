"""Pinned, offline Linux runtime; no host repository, upstream URL or secret mounts."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import runpy
import secrets
import shutil
import subprocess
import tempfile
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
RT = runpy.run_path(str(HERE.parent/'linux-runtime/offline_probe.py'))
SYSTEM = 'dfa6d5861f51ddb5112a7c92e560752d79c2a89362c0634c8d4f0fc888b21487'
RUNTIME = 'ad35d8d764002adb6812cfb5e97aa55abf887ada0ea7ca9156ff1cbb2d1ed7a8'

@contextmanager
def host(persona, sid):
    scratch = Path(os.environ['LOCALAPPDATA'])/'hermes/cache/scratch'
    dist = scratch/'m0-linux-runtime-20261208-010324/dist'
    native = Path('immutable-native')/RT['N']/'0.1.10/linux-x64-gnu'/RT['SO']
    system = Path(SYSTEM)/'@deepseek-ai/node-addon-system-linux-x64/bin/glibc/system.node'
    addon = scratch/'wey-de-sdk-system-aa3'/system
    pins = [(dist/RT['EXE'], RUNTIME), (dist/native, RT['BINDING']), (addon, SYSTEM)]
    if any(not p.is_file() or RT['digest'](p)!=sha for p,sha in pins): raise ValueError('RUNTIME_PINS')
    with tempfile.TemporaryDirectory(dir=scratch, prefix='weekly-dsh-') as directory:
        base=Path(directory); cfg=base/'profile'; cfg.mkdir(); out=base/'return'; out.mkdir()
        deployment=base/'deployment'; data=base/'data'; product=base/'product'
        for d in [deployment,data,product]:d.mkdir()
        root=HERE.parents[2]
        for f in ('sales.csv','refunds.csv'):shutil.copyfile(root/'qa/fixtures/sales-week'/f,data/f)
        for f in ('aggregate.mjs','core.mjs','dsh.mjs'):shutil.copyfile(root/'de-client/tools/weekly-sales'/f,product/f)
        owner={'org_id':'A','employee_id':'A-sales','instance_id':'inst-a'}
        (deployment/'binding.json').write_text(json.dumps({**owner,'session_id':sid}),encoding='utf8')
        def grants(rev,enabled):
            p=deployment/'grants.next'; p.write_text(json.dumps({**owner,'revision':rev,'enabled':enabled,'datasets':['weekly-sales'],'week_start':'2026-11-30','utc_offset':'+08:00'}),encoding='utf8');p.replace(deployment/'grants.json')
        grants(1,True)
        shutil.copyfile(HERE/'transport.mjs',cfg/'transport.mjs')
        disabled=('llm-deepseek','deepseek-auth','deepseek-llm-api-extensions','plugin-package-inventory-deepseek',
                  'session-log-deepseek','tool-fs','terminal-bash','terminal-pwsh','persistent-bash','persistent-pwsh',
                  'pty','subprocess','llm-retry','mcp-resources')
        rows=[{'id':k,'disabled':True} for k in disabled]+[
            {'id':'system-prompt','config':{'includeHarnessIdentity':False,'includeRuntimeContext':False,'personaPrefix':persona}},
            {'insert':[{'id':'qa-pi','name':'@deepseek-ai/dsh-llm-pi-ai'},{'id':'de-sales','name':'/de-product/dsh.mjs'},{'id':'qa-transport','name':'/cfg/transport.mjs'}]}]
        (cfg/'profile.yml').write_text(json.dumps(rows,ensure_ascii=False),encoding='utf8')
        name='de-weekly-qa-'+secrets.token_hex(8)
        args=['docker','run','--rm','--name',name,'-i','--pull=never','--network','none','--read-only','--cap-drop','ALL',
              '--security-opt','no-new-privileges','--user','65534:65534','--pids-limit','96','--memory','1g',
              '--tmpfs','/tmp:rw,nosuid,nodev,noexec,size=256m']
        for src,dst in [(dist/RT['EXE'],'/dist/'+RT['EXE']), (dist/native,'/dist/'+native.as_posix()),
                        (addon,'/pinned-system/system.node'),(cfg,'/cfg'),(out,'/de-return'),(product,'/de-product'),(data,'/de-data'),(deployment,'/de-deployment')]:
            args+=['--mount','type=bind,src='+src.as_posix()+',dst='+dst+',readonly']
        cache='/tmp/home/.cache/pkg/'+system.as_posix()
        shell=('set -eu; umask 077; mkdir -p /tmp/dsh '+cache.rsplit('/',1)[0]+'; ln -s /pinned-system/system.node '+cache+
               '; cd /tmp/home; exec env -i HOME=/tmp/home DSH_HOME=/tmp/dsh PATH=/usr/bin:/bin DSH_TELEMETRY_DISABLED=1 NARB_NATIVE_CACHE_DIR=/dist/immutable-native timeout 420 "$@"')
        args+=['--entrypoint','/bin/sh',RT['IMAGE'],'-c',shell,'qa','/dist/'+RT['EXE'],'--profile','sdk-minimal','--patch','/cfg/profile.yml']
        proc=subprocess.Popen(args,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        try: yield SimpleNamespace(proc=proc,out=out,name=name,grants=grants,productHashes={f.name:RT['digest'](f) for f in product.iterdir()})
        finally:
            if proc.poll() is None:
                try: subprocess.run(['docker','rm','-f',name],capture_output=True,timeout=15,check=False)
                finally:
                    if proc.poll() is None: proc.kill()
            proc.wait(timeout=10)
            for stream in (proc.stdin,proc.stdout,proc.stderr):
                try: stream.close()
                except OSError: pass