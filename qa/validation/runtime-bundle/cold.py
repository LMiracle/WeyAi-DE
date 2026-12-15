"""Independent consumer: only a read-only installed tree, never the issuer inputs or archive."""
import hashlib,json,os,select,subprocess,sys,time
from pathlib import Path

ACTIVE=Path('/seat/active'); EXE=ACTIVE/'deepseek-harness-sdk-runtime-linux-x64'

def main():
    # Trusted validator rechecks pinned approval, live host, signature and all installed bytes at launch.
    v=subprocess.run([sys.executable,'-I','-B','/trusted/install.py','verify','/root.der','/registration.json','/seat'],stdout=subprocess.PIPE,check=False,timeout=45)
    if v.returncode: print(v.stdout.decode().strip());return v.returncode
    m=json.loads((ACTIVE/'manifest.json').read_bytes()); checked=json.loads(v.stdout); seen={}
    for name in m['files']:
        seen[name]=subprocess.check_output(['/usr/bin/sha256sum',str(ACTIVE/name)],text=True).split()[0]
    assert seen==m['files']==checked['files']
    os.umask(0o077); home=Path('/tmp/home'); home.mkdir(); dsh=Path('/tmp/dsh');dsh.mkdir()
    cache=next(x for x in m['files'] if x.endswith('/system.node')); link=home/'.cache'/cache
    link.parent.mkdir(parents=True); link.symlink_to(ACTIVE/cache)
    env={'HOME':str(home),'DSH_HOME':str(dsh),'PATH':'/usr/bin:/bin','DSH_TELEMETRY_DISABLED':'1','NARB_NATIVE_CACHE_DIR':str(ACTIVE/'immutable-native')}
    # Only built-in declarative plugins. No credentials, JS file, provider connection or prompt.
    off=['llm-deepseek','deepseek-auth','deepseek-llm-api-extensions','session-log-deepseek','plugin-package-inventory-deepseek','tool-fs','terminal-bash','terminal-pwsh','persistent-bash','persistent-pwsh','pty','subprocess','llm-retry','mcp-resources']
    persona=m['config']['soul']+'\n'+m['config']['rules']; profile=Path('/tmp/qa-profile.json')
    cfg={'providers':{'de-offline-qa':{'displayName':'QA only','api':'openai-completions','baseURL':'http://127.0.0.1:1/v1','models':[{'id':'no-inference','input':['text'],'contextWindow':16384,'maxTokens':1024}]}}}
    profile.write_text(json.dumps([{'id':x,'disabled':True} for x in off]+[{'id':'system-prompt','config':{'includeHarnessIdentity':False,'includeRuntimeContext':False,'personaPrefix':persona}},{'insert':[{'id':'de-control','name':'@deepseek-ai/dsh-llm-pi-ai','config':cfg}]}]),encoding='utf8')
    version=subprocess.run([str(EXE),'--version'],capture_output=True,text=True,env=env,cwd=home,timeout=20,check=True).stdout.strip();assert version=='0.2.3-alpha.3',version
    with open('/tmp/sdk.stderr','wb') as err:
        p=subprocess.Popen([str(EXE),'--profile','sdk-minimal','--patch',str(profile)],cwd=home,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=err,bufsize=0)
        try:
            proc_exe=os.readlink('/proc/%d/exe'%p.pid);assert proc_exe==str(EXE),proc_exe
            def rpc(i,method,params):
                p.stdin.write(json.dumps(dict(jsonrpc='2.0',id=i,method=method,params=params)).encode()+b'\n'); end=time.monotonic()+30
                while time.monotonic()<end and select.select([p.stdout],[],[],max(0,end-time.monotonic()))[0]:
                    line=p.stdout.readline(32768)
                    if not line:break
                    msg=json.loads(line)
                    if msg.get('id')==i:
                        assert msg.get('jsonrpc')=='2.0' and 'result' in msg,msg
                        return msg
                raise RuntimeError('SDK_NO_REPLY:'+method)
            init=rpc('probe-init','initialize',dict(cwd=str(home),provider='de-offline-qa',model='no-inference'))
            assert init['result']['serverInfo']['name']=='deepseek-harness-sdk-runtime' and init['result']['serverInfo']['version']
            shutdown=rpc('probe-stop','shutdown',{});assert shutdown['result']=={}
            p.stdin.close(); rc=p.wait(timeout=15);assert rc==0
        finally:
            if p.poll() is None:p.kill();p.wait(timeout=5)
            p.stdout.close();p.stdin.close()
    print(json.dumps(dict(installed_sha256=seen,manifest_sha256=checked['manifest_sha256'],live_exe=proc_exe,cli_version=version,version_exit=0,initialize=init,shutdown=shutdown,sdk_exit=rc,im='NOT_RUN',inference='NOT_RUN')));return 0

if __name__=='__main__':sys.exit(main())
