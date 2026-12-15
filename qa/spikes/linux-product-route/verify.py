"""Probe the unmodified WeyAi account Host entry in an offline Linux DSH. No inference."""
import argparse
import hashlib
import json
import queue
import runpy
import shutil
import struct
import subprocess
import tarfile
import tempfile
import threading
import time
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
RT = runpy.run_path(str(HERE.parent / 'linux-runtime/offline_probe.py'))
ASAR = 'f4bc94a3991ad1d1a0d489038bf4165e4844537dd2360889e9672bcf592ede7b'
HOST = '9fa18d5e78132ead2ff150b627ae9c1fe6be44c50fe296029819f62503ff04cb'
ROUTES = {'weyai': 'weyai-chat', 'weyai-anthropic': 'weyai-claude'}
NO_LOGIN = 'WeyAi 账号未登录，请登录后重试'


def check(ok, label):
    if not ok:
        raise ValueError(label)


def stage(root, asar, wheel, native):
    for path, expected in [(asar, ASAR), (wheel, RT['WHEEL']), (native, RT['TAR'])]:
        check(RT['digest'](path) == expected, 'unexpected source bytes: ' + path.name)
    with zipfile.ZipFile(wheel) as w:
        for name in [RT['EXE'], RT['EXE']+'-rg', 'linux-x64/downloads.json']:
            with w.open('deepseek_harness_runtime/runtime/'+name) as f:
                RT['copy'](f, root/name)
    for name in [RT['EXE'], RT['EXE']+'-rg']:
        (root/name).chmod(0o755)
    so = root/'immutable-native'/RT['N']/'0.1.10/linux-x64-gnu'/RT['SO']
    with tarfile.open(native) as t, t.extractfile('package/prebuilt/'+RT['SO']) as f:
        RT['copy'](f, so)
    check(RT['digest'](so) == RT['BINDING'], 'native binding mismatch')
    prod = root/'product'
    files = {}
    with asar.open('rb') as f:
        _, size, _, length = struct.unpack('<IIII', f.read(16))
        tree = json.loads(f.read(length))
        for sub in ['dsh', 'node_modules', '@weyai', 'dsh-account']:
            tree = tree['files'][sub]
        for rel in ['package.json', 'lib/index.js', 'LICENSE-2.x.txt', 'THIRD-PARTY-NOTICES.txt']:
            entry = tree
            for part in rel.split('/'):
                entry = entry['files'][part]
            f.seek(8 + size + int(entry['offset']))
            b = f.read(entry['size'])
            files[rel] = hashlib.sha256(b).hexdigest()
            check(files[rel] == entry['integrity']['hash'], 'ASAR entry hash: '+rel)
            dest = prod/rel
            dest.parent.mkdir(exist_ok=True, parents=True)
            dest.write_bytes(b)
    check(files['lib/index.js'] == HOST, 'product Host JS drift')
    info = json.loads((prod/'package.json').read_bytes())
    check((info['name'], info['version'], info['exports']['.']) == ('@weyai/dsh-account','3.0.0','./lib/index.js'), 'package identity')
    shutil.copyfile(HERE/'observer.mjs', root/'observer.mjs')
    return files


def overlay(case):
    disabled = ['llm-deepseek','deepseek-auth','session-log-deepseek','plugin-package-inventory-deepseek','persistent-bash','persistent-pwsh','terminal-bash','terminal-pwsh','tool-fs']
    rows = [{'id':'credentials','name':'@deepseek-ai/dsh-credentials-local'}, {'id':'pi-routes','name':'@deepseek-ai/dsh-llm-pi-ai'}]
    if case == 'product':
        rows.append({'id':'weyai-account','name':'/dist/product/lib/index.js','config':{'accountBaseUrl':'http://127.0.0.1:1','allowLoopbackHttp':True}})
    rows.append({'id':'qa-observer','name':'/dist/observer.mjs','config':{'control':case=='control'}})
    return json.dumps([{'id':k,'disabled':True} for k in disabled]+[{'insert':rows}], indent=2)+'\n'


def run_case(root, case):
    product = case == 'product'
    commands, notes, last = [], [], []
    args = ['docker','run','--rm','--pull=never','--network','none','--user','65534:65534','--cap-drop','ALL','--security-opt','no-new-privileges','--read-only','--pids-limit','96','--memory','768m','--tmpfs','/tmp:rw,nosuid,nodev,noexec,size=256m','--mount','type=bind,src='+root.resolve().as_posix()+',dst=/dist,readonly','-i','--entrypoint','/bin/sh',RT['IMAGE'],'-c','set -eu; umask 077; mkdir -p /tmp/home /tmp/dsh; cd /tmp/home; exec env -i HOME=/tmp/home DSH_HOME=/tmp/dsh PATH=/usr/bin:/bin DSH_TELEMETRY_DISABLED=1 NARB_NATIVE_CACHE_DIR=/dist/immutable-native timeout 35 "$@"','qa','/dist/'+RT['EXE'],'--profile','sdk-minimal','--patch','/dist/'+case+'.yml']
    p = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf-8', errors='replace')
    wire, signal = queue.Queue(), queue.Queue()

    def reader(stream, err):
        for line in stream:
            if err and 'DE_OBSERVE ' in line:
                signal.put(json.loads(line.split('DE_OBSERVE ',1)[1]))
            elif err:
                last.append(line.strip()[:400]); del last[:-14]
            else:
                try: wire.put(json.loads(line))
                except ValueError: pass
        if not err: wire.put(None)

    threads = [threading.Thread(target=reader, args=(st,err), daemon=True) for st,err in [(p.stdout,False),(p.stderr,True)]]
    for th in threads: th.start()

    def wait_observation():
        end = time.monotonic()+19
        while time.monotonic() < end:
            try: obs = signal.get(timeout=.25)
            except queue.Empty:
                if p.poll() is not None: break
                continue
            notes.append(obs)
            ready = all(obs[x].get('reason') == NO_LOGIN for x in ('openai','anthropic')) if product else ('de-qa-control' in obs['providers'] if case == 'control' else all(obs[x].get('reachedEnd') for x in ('openai','anthropic')))
            if ready: return obs
        raise ValueError(('observer did not reach expected state',case,notes,last))

    def rpc(method, params):
        i = len(commands)+1
        commands.append(method)
        p.stdin.write(json.dumps({'jsonrpc':'2.0','method':method,'id':i,'params':params})+'\n'); p.stdin.flush()
        end = time.monotonic()+10
        while time.monotonic() < end:
            frame = wire.get(timeout=max(.01,end-time.monotonic()))
            check(frame is not None, 'unexpected SDK exit')
            if frame.get('id') == i: return frame
        raise TimeoutError(method)

    try:
        snap = wait_observation()
        for name in ('openai','anthropic'):
            check(not snap[name]['hasAuth'] and snap[name]['reachedEnd'] == (not product), 'header disposition')
        check(set(snap['providers']) == ({'de-qa-control'} if case == 'control' else set()), ('unexpected providers',snap))
        if case != 'control':
            results = {}
            for route, model in ROUTES.items():
                frame = rpc('initialize',{'cwd':'/tmp/home','provider':route,'model':model})
                check(frame.get('error') == {'code':-32603,'message':f'no adapter registered for provider "{route}"'},frame)
                results[route] = frame['error']
        else:
            frame = rpc('initialize',{'cwd':'/tmp/home','provider':'de-qa-control','model':'qa-only'})
            check(frame.get('result',{}).get('serverInfo',{}).get('name')=='deepseek-harness-sdk-runtime',frame)
            results = frame['result']
        check(rpc('shutdown',{}).get('result') == {},'shutdown not acknowledged')
    finally:
        p.stdin.close(); rc=p.wait(timeout=39)
        for th in threads: th.join(1)
    check(rc == 0, ('process status',rc,last))
    return {'mode':case,'instrument':'Host header-preparation event only; no HTTP request or model turn','observed':snap,'sdk':results,'wireMethods':commands,'exit':rc}


def main():
    ap = argparse.ArgumentParser()
    for arg in ['asar','wheel','native','scratch']: ap.add_argument(arg,type=Path)
    a = ap.parse_args()
    with tempfile.TemporaryDirectory(prefix='de-account-', dir=a.scratch) as td:
        root=Path(td); files=stage(root,a.asar,a.wheel,a.native)
        cases = ['bare','product','control']
        for case in cases: (root/(case+'.yml')).write_text(overlay(case),encoding='utf-8')
        results=[run_case(root,case) for case in cases]
    print(json.dumps({'scope':'Linux SDK plus original WeyAi3 account plugin build i; no IM, grant, fallback invocation or inference','asarSha256':ASAR,'wheelSha256':RT['WHEEL'],'mountedProduct':files,'runs':results},ensure_ascii=True,indent=2))


if __name__=='__main__': main()
