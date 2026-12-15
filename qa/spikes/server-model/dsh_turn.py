"""Bounded Linux DSH QA turn. Only a one-line synthetic input may reach the approved model."""
import base64, hashlib, json, os, queue, re, runpy, secrets, shutil, subprocess, sys, tempfile, threading, time
from pathlib import Path

HERE=Path(__file__).resolve().parent
endpoint=runpy.run_path(str(HERE/'live_endpoint.py'))
rt=runpy.run_path(str(HERE.parent/'linux-runtime/offline_probe.py'))
PERSONA='You are a test assistant. Reply with only the marker requested by the user.'
class TurnFailure(Exception): pass

def require(test,code):
    if not test:raise TurnFailure(code)

def one_turn(text,org='A',employee='A-sales',conversation='standalone',dry=False):
    match=re.fullmatch(r'Reply with only (DE-[a-f0-9]{16})\.',text)
    require(match and org=='A' and employee=='A-sales' and bool(re.fullmatch(r'[A-Za-z0-9_-]{1,160}',conversation)),'WRONG_SCOPE')
    marker=match.group(1); cfg=None if dry else endpoint['config'](); stage='boot'
    sid='de-'+hashlib.sha256(json.dumps([org,employee,conversation]).encode()).hexdigest()[:24]
    scratch=Path(os.environ['LOCALAPPDATA'])/'hermes/cache/scratch';dist=scratch/'m0-linux-runtime-20261208-010324/dist'
    require(rt['digest'](dist/rt['EXE'])=='ad35d8d764002adb6812cfb5e97aa55abf887ada0ea7ca9156ff1cbb2d1ed7a8','RUNTIME_DIGEST'); require(rt['digest'](dist/'immutable-native'/rt['N']/'0.1.10/linux-x64-gnu'/rt['SO'])==rt['BINDING'],'NATIVE_DIGEST')
    with tempfile.TemporaryDirectory(dir=scratch,prefix='de-one-turn-') as temp:
        base=Path(temp);plugin=base/'config';replies=base/'incoming';plugin.mkdir();replies.mkdir();shutil.copyfile(HERE/'qa-local-transport.mjs',plugin/'transport.mjs')
        disabled=['llm-deepseek','deepseek-auth','deepseek-llm-api-extensions','plugin-package-inventory-deepseek','session-log-deepseek','tool-fs','terminal-bash','terminal-pwsh','persistent-bash','persistent-pwsh','pty','subprocess','llm-retry','mcp-resources']
        rows=[{'id':k,'disabled':True} for k in disabled]+[{'id':'system-prompt','config':{'includeHarnessIdentity':False,'includeRuntimeContext':False,'personaPrefix':PERSONA}},{'insert':[{'id':'qa-pi','name':'@deepseek-ai/dsh-llm-pi-ai'},{'id':'qa-transport','name':'/cfg/transport.mjs'}]}]
        (plugin/'profile.yml').write_text(json.dumps(rows),encoding='utf8');args=['docker','run','--rm','-i','--pull=never','--network','none','--read-only','--cap-drop','ALL','--security-opt','no-new-privileges','--user','65534:65534','--pids-limit','96','--memory','768m','--tmpfs','/tmp:rw,nosuid,nodev,noexec,size=256m']
        for path,mount in [(dist,'/dist'),(replies,'/de-return'),(plugin,'/cfg')]:args+=['--mount','type=bind,src='+path.as_posix()+',dst='+mount+',readonly']
        digest='dfa6d5861f51ddb5112a7c92e560752d79c2a89362c0634c8d4f0fc888b21487'
        rel=digest+'/@deepseek-ai/node-addon-system-linux-x64/bin/glibc/system.node'
        pkg=scratch/'wey-de-sdk-system-aa3';mod=pkg/rel
        shell='set -eu; umask 077; mkdir -p /tmp/home /tmp/dsh; cd /tmp/home; '
        if not mod.exists() and dry:
            mod.parent.mkdir(parents=True,exist_ok=True)
            args+=['--mount','type=bind,src='+mod.parent.as_posix()+',dst=/extract'];shell+="trap 'test ! -f /tmp/home/.cache/pkg/"+rel+" || cp /tmp/home/.cache/pkg/"+rel+" /extract/system.node' EXIT; "
        else:
            require(mod.is_file() and rt['digest'](mod)==digest,'PACKAGED_SYSTEM_DIGEST');args+=['--mount','type=bind,src='+mod.parent.as_posix()+',dst=/pinned-system,readonly'];shell+='mkdir -p /tmp/home/.cache/pkg/'+str(Path(rel).parent.as_posix())+'; ln -s /pinned-system/system.node /tmp/home/.cache/pkg/'+rel+'; '
        shell+='env -i HOME=/tmp/home DSH_HOME=/tmp/dsh PATH=/usr/bin:/bin DSH_TELEMETRY_DISABLED=1 NARB_NATIVE_CACHE_DIR=/dist/immutable-native timeout 110 "$@"'
        args+=['--entrypoint','/bin/sh',rt['IMAGE'],'-c',shell,'qa','/dist/'+rt['EXE'],'--profile','sdk-minimal','--patch','/cfg/profile.yml']
        proc=subprocess.Popen(args,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE);q=queue.Queue();events=[];calls=[];methods=[];shape={};accepted=False;errtypes=[];returned='';msg_id=None
        def read(stream,channel):
            for line in stream:
                if channel=='stderr':
                    if line.startswith(b'DE_QA_REQUEST '):q.put(('forward',line[len(b'DE_QA_REQUEST '):].strip()))
                else:
                    try:v=json.loads(line)
                    except ValueError:continue
                    q.put(('wire',v))
            if channel=='stdout':q.put(('eof',None))
        for stream,chan in [(proc.stdout,'stdout'),(proc.stderr,'stderr')]:threading.Thread(target=read,args=(stream,chan),daemon=True).start()
        def forward(encoded):
            require(not calls and len(encoded)<90000,'MULTIPLE_OR_OVERSIZE');b=json.loads(base64.b64decode(encoded,validate=True));ms=b.get('messages',[])
            roles=[m.get('role') for m in ms];shape.update({'roles':[r if r in ('user','system','developer') else 'other' for r in roles],'tools':len(b.get('tools') or []),'stream':b.get('stream') is True})
            require(b.get('model')=='deployment-chat' and b.get('stream') is True and not b.get('tools') and 1 <= roles.count('user') <= 3 and len(ms) <= 4 and all(r in ('system','developer','user') for r in roles),'UNAPPROVED_WIRE_SHAPE')
            def content(m):
                x=m.get('content');return x if isinstance(x,str) else ''.join(v['text'] for v in x if v.get('type')=='text') if isinstance(x,list) and all(v.get('type')=='text' for v in x) else None
            user_messages=[content(m) for m in ms if m['role']=='user']; synthetic=[msg for msg in user_messages if msg==text];require(len(synthetic)==1,'USER_TEXT_CHANGED'); require(all(isinstance(content(m),str) and len(content(m))<8192 for m in ms),'SYSTEM_SHAPE')
            # Only forward the approved synthetic prompt and the allowed synthetic system persona; do not
            # forward runtime-injected instructions, paths, inventories or any additional request fields.
            payload={'messages':([{'role':'system','content':PERSONA}] if len(ms)>1 else [])+[{'role':'user','content':synthetic[0]}],'stream':True,'max_tokens':256}
            if dry:raise TurnFailure('DRY_WIRE_VALIDATED')
            calls.append('attempt');status,media,data=endpoint['send'](cfg,payload);require(status==200 and media=='text/event-stream','NOT_CHAT_SSE');require(cfg[3].encode() not in data,'UNSAFE_RESPONSE')
            textparts=[];stop=False;done=False
            for line in data.splitlines():
                if not line.startswith(b'data:'):continue
                item=line[5:].strip()
                if item==b'[DONE]':done=True;continue
                for c in json.loads(item).get('choices',[]):
                    if c.get('index',0)!=0:continue
                    delta=c.get('delta',{});require(not delta.get('tool_calls') and not delta.get('function_call'),'UPSTREAM_TOOL');textparts.append(delta.get('content') or '');stop|=c.get('finish_reason')=='stop'
            require(done and stop and ''.join(textparts).strip()==marker,'UPSTREAM_FINAL_MISMATCH');calls.append('http200_sse_exact');tmp=replies/'pending';tmp.write_bytes(data);tmp.replace(replies/'reply.sse')
        def rpc(method,params):
            nonlocal stage
            stage=method;methods.append(method);i=len(methods);proc.stdin.write((json.dumps({'jsonrpc':'2.0','id':i,'method':method,'params':params})+'\n').encode());proc.stdin.flush();until=time.monotonic()+100
            while time.monotonic()<until:
                ch,v=q.get(timeout=max(.1,until-time.monotonic()));require(ch!='eof','DSH_EXIT')
                if ch=='forward':forward(v);continue
                if v.get('id')==i:
                    if 'error' in v:
                        e=v['error'];raise TurnFailure('SDK_ERROR_'+str(e.get('code')))
                    return v['result']
                if v.get('method')=='session.event' and v.get('params',{}).get('sessionId')==sid:events.append(v['params']['event'])
            raise TurnFailure('SDK_TIMEOUT')
        try:
            init=rpc('initialize',{'cwd':'/tmp/home','provider':'weyai','model':'deployment-chat','maxTokens':256});require(init['serverInfo']['name']=='deepseek-harness-sdk-runtime','HANDSHAKE')
            result=rpc('session/prompt',{'sessionId':sid,'contentBlocks':[{'type':'text','text':text}]});msg_id=result.get('messageId');require(msg_id,'NO_ENQUEUE');rpc('session/wait',{'sessionId':sid});rpc('shutdown',{})
            for e in events:
                d=e.get('data',{})
                if e['type']=='agent/inbox/spliced':accepted|=any(m.get('id')==msg_id for m in d.get('inserted',[]))
                if e['type']=='assistant/message':returned=''.join(s['text'] for s in d['message']['content'] if s['type']=='text').strip()
                if e['type']=='turn/end':errtypes.append(d.get('reason',{}).get('kind'))
            require(accepted and returned==marker and errtypes==['completed'] and calls==['attempt','http200_sse_exact'],'TURN_NOT_COMPLETED')
        except Exception as e:
            code=str(e) if isinstance(e,(TurnFailure,endpoint['ProbeError'])) else type(e).__name__; local_reasons=[v.get('data',{}).get('reason',{}) for v in events if v['type']=='turn/end'] if dry else [];diagnostic={'at':stage,'code':code,'wire':shape,'provider_attempts':int(bool(calls)),'seen_events':sorted({v['type'] for v in events if re.fullmatch(r'[\w/-]{1,80}',v.get('type',''))}),'turn_end':errtypes,'offline_only_reasons':local_reasons};raise TurnFailure(json.dumps(diagnostic)) from None
        finally:
            if proc.poll() is None and (not methods or methods[-1]!='shutdown'):
                # Unblock a rejected local request without synthesizing an answer.
                if not (replies/'reply.sse').exists(): (replies/'reply.sse').write_bytes(b'')
                try:proc.stdin.write(b'{"jsonrpc":"2.0","method":"shutdown","id":999,"params":{}}\n');proc.stdin.flush()
                except OSError:pass
            proc.stdin.close();rc=proc.wait(timeout=120)
        require(rc==0,'DSH_PROCESS_EXIT');return returned,{'scope':'test-bound org-A DSH turn; host-only key, single-turn proxy, not released DE-Server','org_id':org,'employee':employee,'conversation':conversation,'sdkSession':sid,'sdkMessageId':msg_id,'registeredProvider':'weyai','endpoint_requests':1,'http':200,'upstream_sse_marker_exact':True,'enqueued_id_matched':accepted,'dsh_marker_exact':True,'finish':errtypes,'wireMethods':methods,'tools_sent':shape['tools'],'process_exit':rc}

if __name__=='__main__':
    try:
        _,result=one_turn('Reply with only DE-'+secrets.token_hex(8)+'.',dry='--dry' in sys.argv);print(json.dumps(result));sys.exit(0)
    except TurnFailure as e:print(str(e));sys.exit(1)
    except Exception as e:print(type(e).__name__);sys.exit(1)
