import json,os,shutil,subprocess,tempfile,runpy
from contextlib import contextmanager
from pathlib import Path
HERE=Path(__file__).resolve().parent
rt=runpy.run_path(str(HERE.parent/'linux-runtime/offline_probe.py'))
PERSONA='You are a test assistant. Reply with only the marker requested by the user.'
def require(value,code):
 if not value:raise ValueError(code)
@contextmanager
def host():
    scratch=Path(os.environ['LOCALAPPDATA'])/'hermes/cache/scratch';dist=scratch/'m0-linux-runtime-20261208-010324/dist'
    require(rt['digest'](dist/rt['EXE'])=='ad35d8d764002adb6812cfb5e97aa55abf887ada0ea7ca9156ff1cbb2d1ed7a8','RUNTIME_DIGEST'); require(rt['digest'](dist/'immutable-native'/rt['N']/'0.1.10/linux-x64-gnu'/rt['SO'])==rt['BINDING'],'NATIVE_DIGEST')
    with tempfile.TemporaryDirectory(dir=scratch,prefix='de-two-dms-') as temp:
        base=Path(temp);plugin=base/'config';replies=base/'incoming';plugin.mkdir();replies.mkdir();shutil.copyfile(HERE/'transport.mjs',plugin/'transport.mjs')
        disabled=['llm-deepseek','deepseek-auth','deepseek-llm-api-extensions','plugin-package-inventory-deepseek','session-log-deepseek','tool-fs','terminal-bash','terminal-pwsh','persistent-bash','persistent-pwsh','pty','subprocess','llm-retry','mcp-resources']
        rows=[{'id':k,'disabled':True} for k in disabled]+[{'id':'system-prompt','config':{'includeHarnessIdentity':False,'includeRuntimeContext':False,'personaPrefix':PERSONA}},{'insert':[{'id':'qa-pi','name':'@deepseek-ai/dsh-llm-pi-ai'},{'id':'qa-transport','name':'/cfg/transport.mjs'}]}]
        (plugin/'profile.yml').write_text(json.dumps(rows),encoding='utf8');args=['docker','run','--rm','-i','--pull=never','--network','none','--read-only','--cap-drop','ALL','--security-opt','no-new-privileges','--user','65534:65534','--pids-limit','96','--memory','1g','--tmpfs','/tmp:rw,nosuid,nodev,noexec,size=256m']
        for path,mount in [(dist,'/dist'),(replies,'/de-return'),(plugin,'/cfg')]:args+=['--mount','type=bind,src='+path.as_posix()+',dst='+mount+',readonly']
        digest='dfa6d5861f51ddb5112a7c92e560752d79c2a89362c0634c8d4f0fc888b21487'
        rel=digest+'/@deepseek-ai/node-addon-system-linux-x64/bin/glibc/system.node'
        pkg=scratch/'wey-de-sdk-system-aa3';mod=pkg/rel
        shell='set -eu; umask 077; mkdir -p /tmp/home /tmp/dsh; cd /tmp/home; '
        require(mod.is_file() and rt['digest'](mod)==digest,'PACKAGED_SYSTEM_DIGEST');args+=['--mount','type=bind,src='+mod.parent.as_posix()+',dst=/pinned-system,readonly'];shell+='mkdir -p /tmp/home/.cache/pkg/'+str(Path(rel).parent.as_posix())+'; ln -s /pinned-system/system.node /tmp/home/.cache/pkg/'+rel+'; '
        shell+='env -i HOME=/tmp/home DSH_HOME=/tmp/dsh PATH=/usr/bin:/bin DSH_TELEMETRY_DISABLED=1 NARB_NATIVE_CACHE_DIR=/dist/immutable-native timeout 145 "$@"'
        args+=['--entrypoint','/bin/sh',rt['IMAGE'],'-c',shell,'qa','/dist/'+rt['EXE'],'--profile','sdk-minimal','--patch','/cfg/profile.yml']
        proc=subprocess.Popen(args,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        try:yield proc,replies
        finally:
            if proc.poll() is None:
                try:proc.stdin.write(b'{"jsonrpc":"2.0","id":999,"method":"shutdown","params":{}}\n');proc.stdin.flush()
                except OSError:pass
            proc.stdin.close()
            proc.wait(timeout=155)
