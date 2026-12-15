"""Two isolated DSHs for one room; separate private-chat DSH. No remote model transport."""
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
import os,sys,json,hashlib,secrets,shutil,subprocess,tempfile
H=Path(__file__).resolve().parent;ROOT=H.parents[2];TOOLS=ROOT/'qa/spikes/weekly-tool-dsh';sys.path.insert(0,str(TOOLS))
from host import RT,RUNTIME,SYSTEM
from sdk import SDK,need
from run import verify_audit
from policy import NAME,TOOL,exact
from peer import chunks

def h(b): return hashlib.sha256(b.encode() if isinstance(b,str) else b).hexdigest()
@contextmanager
def runtime(proj,unit,employee,conversation):
    scratch=Path(os.environ['LOCALAPPDATA'])/'hermes/cache/scratch';dist=scratch/'m0-linux-runtime-20261208-010324/dist';native=Path('immutable-native')/RT['N']/'0.1.10/linux-x64-gnu'/RT['SO'];system=Path(SYSTEM)/'@deepseek-ai/node-addon-system-linux-x64/bin/glibc/system.node';addon=scratch/'wey-de-sdk-system-aa3'/system
    for f,pin in [(dist/RT['EXE'],RUNTIME),(dist/native,RT['BINDING']),(addon,SYSTEM)]:need(RT['digest'](f)==pin,'DSH_PIN')
    with tempfile.TemporaryDirectory(dir=scratch,prefix=proj+'-') as tmp:
        base=Path(tmp); cfg=base/'cfg';data=base/'data';depl=base/'deployment';out=base/'return';prod=base/'product'
        for d in (cfg,data,depl,out,prod):d.mkdir()
        for f in ('refunds.csv','sales.csv'):shutil.copyfile(ROOT/'qa/fixtures/sales-week'/f,data/f)
        for f in ('dsh.mjs','core.mjs','aggregate.mjs'):shutil.copyfile(ROOT/'de-client/tools/weekly-sales'/f,prod/f)
        sid='de-'+secrets.token_hex(12);name=proj+'-'+unit;owner={'org_id':'A','employee_id':employee,'instance_id':unit};binding={**owner,'session_id':sid}
        (depl/'binding.json').write_text(json.dumps(binding));(depl/'grants.json').write_text(json.dumps(dict(owner,revision=1,enabled=True,datasets=['weekly-sales'],week_start='2026-11-30',utc_offset='+08:00')))
        shutil.copyfile(TOOLS/'transport.mjs',cfg/'transport.mjs');disabled='llm-deepseek deepseek-auth deepseek-llm-api-extensions plugin-package-inventory-deepseek session-log-deepseek tool-fs terminal-bash terminal-pwsh persistent-bash persistent-pwsh pty subprocess llm-retry mcp-resources'.split()
        persona='You are the '+employee.split('-')[-1]+' assistant.';plugins=[{'id':x,'disabled':True} for x in disabled]+[{'id':'system-prompt','config':{'includeHarnessIdentity':False,'includeRuntimeContext':False,'personaPrefix':persona}},{'insert':[{'id':'qa-pi','name':'@deepseek-ai/dsh-llm-pi-ai'},{'id':'authorized-read','name':'/de-product/dsh.mjs'},{'id':'loopback','name':'/cfg/transport.mjs'}]}];(cfg/'profile.yml').write_text(json.dumps(plugins))
        mounts=[(dist/RT['EXE'],'/dist/'+RT['EXE']),(dist/native,'/dist/'+native.as_posix()),(addon,'/pinned-system/system.node'),(cfg,'/cfg'),(out,'/de-return'),(prod,'/de-product'),(data,'/de-data'),(depl,'/de-deployment')];cache='/tmp/home/.cache/pkg/'+system.as_posix();shell='set -eu; umask 077; mkdir -p /tmp/dsh '+cache.rsplit('/',1)[0]+'; ln -s /pinned-system/system.node '+cache+'; cd /tmp/home; exec env -i HOME=/tmp/home DSH_HOME=/tmp/dsh PATH=/usr/bin:/bin DSH_TELEMETRY_DISABLED=1 NARB_NATIVE_CACHE_DIR=/dist/immutable-native timeout 450 /dist/'+RT['EXE']+' --profile sdk-minimal --patch /cfg/profile.yml'
        service=dict(image='mysql:8.0.40',network_mode='none',read_only=True,user='65534:65534',cap_drop=['ALL'],security_opt=['no-new-privileges'],pids_limit=96,mem_limit='1g',tmpfs=['/tmp:rw,nosuid,nodev,noexec,size=256m'],entrypoint=['/bin/sh','-c',shell],volumes=[{'type':'bind','source':p.as_posix(),'target':dst,'read_only':True} for p,dst in mounts]);(base/'compose.json').write_text(json.dumps({'services':{unit:service}}));(base/'empty').touch()
        need(subprocess.check_output(['docker','image','inspect','mysql:8.0.40','--format','{{.Id}}'],text=True).strip()==RT['IMAGE'],'IMAGE_PIN');cmd=['docker','compose','--ansi','never','--env-file',str(base/'empty'),'-p',proj,'-f',str(base/'compose.json'),'run','--rm','-T','--no-deps','--pull','never','--name',name,unit];p=subprocess.Popen(cmd,cwd=base,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        try:
            e=SDK(SimpleNamespace(proc=p,out=out),sid);server=e.initialize();spec=json.loads(subprocess.check_output(['docker','inspect','--format','{{json .HostConfig}}',name]));need(spec['NetworkMode']=='none' and spec['ReadonlyRootfs'] and spec['CapDrop']==['ALL'] and not spec['Privileged'],'RUNTIME_ISOLATION');label=subprocess.check_output(['docker','inspect','--format','{{index .Config.Labels "com.docker.compose.project"}}',name],text=True).strip();need(label==proj,'PROJECT_BINDING');yield e,dict(server=server,container=name,session=sid,binding=binding,conversation=conversation,runtimeSha256=RUNTIME,image=RT['IMAGE'],sdkNetwork=spec['NetworkMode'],personaSha256=h(persona),toolHashes={f.name:RT['digest'](f) for f in prod.iterdir()})
            e.request('shutdown',{});need(p.wait(timeout=20)==0,'DSH_STOP')
        finally:
            if p.poll() is None:
                if subprocess.run(['docker','inspect','--format','{{index .Config.Labels "com.docker.compose.project"}}',name],capture_output=True,text=True).stdout.strip()==proj:subprocess.run(['docker','rm','-f',name],capture_output=True,timeout=15)
                if p.poll() is None:p.kill()
            p.wait(timeout=10)
            for s in (p.stdin,p.stdout,p.stderr):s.close()

def turn(e,event):
    # This is an explicitly SCRIPTED model peer. DSH itself dispatches the registered
    # tool, not the QA driver. Amounts for the peer's text come from the SDK tool result.
    text=event['text'];employee=event['employee'];w0=len(e.wires);a0=len(e.audits);v0=len(e.events);call=None
    req=e.prompt(text);e.wait(lambda:len(e.wires)==w0+1 and req in e.replies);mid=e.replies.pop(req)['messageId'];wire=e.wires[-1];need(exact(wire['tools'],[TOOL]) and any(m.get('content')==[{'text':text,'type':'text'}] for m in wire['messages']),'WIRE_INPUT');need(all(t not in json.dumps(wire,ensure_ascii=False) for t in ['GROUP-DM-PRIVATE','GROUP-AFTER-REMOVE','ONLY-B-CONTROL']),'SCOPE');business=text!='你好' and event['case']!='splitReview'
    if business:
        cid='call_'+secrets.token_hex(10);args={'dataset':'weekly-sales','view':'total'};call={'id':cid,'index':0,'type':'function','function':{'name':NAME,'arguments':json.dumps(args)}};e.reply(w0+1,chunks({'tool_calls':[call]},'tool_calls'));e.wait(lambda:len(e.wires)==w0+2 and len(e.audits)>=a0+6);verify_audit(e.audits[a0:],e.sid,cid,True);tools=[v for v in e.events[v0:] if v['type']=='tool/result'];need(len(tools)==1 and not tools[0]['data']['message']['isError'],'SDK_RESULT');m=e.wires[-1]['messages'][-1];need(m['role']=='tool' and m['tool_call_id']==cid,'TOOL_CHAIN');result=json.loads(m['content']);need(result=={'sales':230,'refunds':30,'net':200},'FIXTURE_TRUTH');answer=('销售额为'+str(result['sales'])+'元。') if employee=='A-sales' else ('退款额为'+str(result['refunds'])+'元。');idx=w0+2
    elif event['case']=='splitReview':
        last=[m for m in wire['messages'] if m['role']=='tool'][-1];need(employee=='A-finance' and '销售额为230元。' in text,'REVIEW_INPUT');answer='补充退款部分：'+str(json.loads(last['content'])['refunds'])+'元。';idx=w0+1
    else:answer='你好，有什么需要我协助的？';idx=w0+1
    e.reply(idx,chunks({'content':answer},'stop'));e.wait(lambda:any(x['type']=='turn/end' for x in e.events[v0:]));e.request('session/wait',{'sessionId':e.sid});ev=e.events[v0:];end=[x for x in ev if x['type']=='turn/end'];last=[x for x in ev if x['type']=='assistant/message'][-1]['data']['message'];need(end[-1]['data']['reason']=={'kind':'completed'} and last['content']==[{'type':'text','text':answer}] and last['source']['kind']=='model','SDK_FINAL');aud=e.audits[a0:];tc=[x['data'] for x in ev if x['type']=='tool/call'];need(len(tc)==int(business) and (not tc or tc[0]['callId']==cid) and len(aud)==(6 if business else 0),'TOOL_COUNT');return answer,dict(employee=employee,room=event['conversation'],root=event['root'],case=event['case'],session=e.sid,promptId=mid,promptHash=h(text),answerHash=h(answer),answerId=last['id'],toolCalls=[{'name':c['name'],'callId':c['callId']} for c in tc],audit=aud,scriptedModelCalls=len(e.wires)-w0)
