"""Native Linux DSH tool acceptance: default offline; --live consumes one non-retryable grant."""
import argparse,hashlib,json,re,runpy,secrets,subprocess,sys,time
from collections import Counter
from contextlib import ExitStack
from datetime import datetime
from pathlib import Path
from host import host,RUNTIME,RT
from sdk import SDK,Gate,need,parse
from policy import PERSONA,Q_TOTAL,Q_REGION,Q_UNKNOWN,Q_REVOKED,TOOL,NAME,exact,gate,clean_response,answer_value
from peer import peer,chunks

HERE=Path(__file__).resolve().parent;QA=HERE.parents[1];EVID=QA/'evidence'
def h(b):return hashlib.sha256(b if isinstance(b,bytes) else b.encode()).hexdigest()
def canonical(o):return json.dumps(o,ensure_ascii=False,sort_keys=True,separators=(',',':'))
def save(path,obj):
    tmp=path.with_suffix('.part');tmp.write_text(json.dumps(obj,indent=2,ensure_ascii=False)+'\n',encoding='utf8');tmp.replace(path)
def local_settings(name):
    c=json.loads(subprocess.check_output(['docker','inspect',name]))[0];hc=c['HostConfig'];m=c['Mounts'];binds=[x for x in m if x['Type']=='bind'];ds=sorted(x['Destination'] for x in binds);expected=sorted(['/dist/'+RT['EXE'],'/dist/immutable-native/'+RT['N']+'/0.1.10/linux-x64-gnu/'+RT['SO'],'/pinned-system/system.node','/cfg','/de-return','/de-product','/de-data','/de-deployment'])
    need(c['Image']==RT['IMAGE'] and hc['NetworkMode']=='none' and hc['ReadonlyRootfs'] is True and c['Config']['User']=='65534:65534' and not hc['Privileged'] and hc['CapDrop']==['ALL'] and 'no-new-privileges' in hc['SecurityOpt'] and ds==expected and all(not b['RW'] for b in binds) and 'noexec' in hc['Tmpfs']['/tmp'],'CONTAINER_BOUNDARY')
    return {'image':c['Image'],'user':c['Config']['User'],'network':hc['NetworkMode'],'readOnlyRoot':True,'capDrop':hc['CapDrop'],'noNewPrivileges':True,'tmpNoexec':True,'readonlyBindMounts':ds,'dataMountFiles':['refunds.csv','sales.csv']}
def ordered(ev,types):return [x for x in ev if x['type'] in types]

def verify_audit(rows,sid,cid,positive):
    typ=['decision','data-open','data-read','data-open','data-read','complete'] if positive else ['decision'];need([a['type'] for a in rows]==typ and all(a['callId']==cid and a['sessionId']==sid for a in rows),'AUDIT_CHAIN');need(rows[0]['allow'] is positive,'AUDIT_DECISION')
    if positive:
        need(all(a.get('revision')==1 for a in rows) and [a['file'] for a in rows[1:-1]]==['sales.csv','sales.csv','refunds.csv','refunds.csv'],'AUDIT_FILES')
    else:need(rows[0]['code']=='ACCESS_DENIED','AUDIT_DENIAL')

def run(mode,preflight=None):
    stamp=datetime.now().strftime('%Y%m%d-%H%M%S');directory=EVID/f't04-tool-dsh-{mode}-{stamp}';directory.mkdir()
    r={'mode':mode,'outcome':'BLOCKED','providerAttempts':0,'localModelAttempts':0,'nativeRuntimeSha256':RUNTIME,'turns':[],'scope':'native SDK + sales adapter/core; not IM or installed employee','forcedToolChoice':False}
    path=directory/'receipt.json';sid='de-'+secrets.token_hex(12);r['sessionId']=sid;history=[];calls=set()
    expect=parse((QA/'fixtures/sales-week/expected.json').read_bytes())  # assertion only; never mounted, never used to construct model replies
    def checkpoint():save(path,r)
    def send(body):
        key='providerAttempts' if mode=='live' else 'localModelAttempts';need(r[key]<(2 if mode=='live' else 8),'BUDGET')
        if mode=='live':
            nonlocal config
            if config is None:config=endpoint['config']()  # only after the actual first wire passes
        r[key]+=1;checkpoint()  # count attempted sends, even on timeout or non-200
        return model(body)
    try:
        with ExitStack() as stack:
            holder=stack.enter_context(host(PERSONA,sid));e=SDK(holder,sid);r['runtimeName']=e.initialize();r['container']=local_settings(holder.name);r['productSha256']=holder.productHashes
            if mode=='offline':model=stack.enter_context(peer())
            else:
                need(preflight and preflight['outcome']=='PASS' and preflight['mode']=='offline' and preflight['productSha256']==holder.productHashes,'OFFLINE_PREFLIGHT');r['offlinePreflight']=preflight['sessionId'];config=None
                endpoint=runpy.run_path(str(HERE.parent/'server-model/live_endpoint.py'))
                def model(body):
                    status,media,data=endpoint['send'](config,body);need(config[3].encode() not in data,'CREDENTIAL_ECHO');return status,media,data
            cases=[('total',Q_TOTAL),('region',Q_REGION),('unknown',Q_UNKNOWN),('revoked',Q_REVOKED)] if mode=='offline' else [('total',Q_TOTAL)]
            for n,(label,question) in enumerate(cases,1):
                pos=label in ('total','region');args={'dataset':'other-sales' if label=='unknown' else 'weekly-sales','view':'region' if label=='region' else 'total'};t={'case':label,'turn':n,'grantRevisionAtPrompt':2 if label=='revoked' else 1,'wires':[],'sdkEvents':[]};r['turns'].append(t)
                if label=='revoked':holder.grants(2,False);t['atomicRevocationAfterPreviousTurn']=True
                wstart=len(e.wires);astart=len(e.audits);estart=len(e.events);req=e.prompt(question);slot=wstart+1;e.wait(lambda:len(e.wires)==slot and req in e.replies);mid=e.replies.pop(req)['messageId'];t['sdkPromptId']=mid
                def wire(step,call=None,content=None):
                    w=e.wires[wstart+step-1];b=gate(w,history,question,call,content);t['wires'].append({'step':step,'rawSha256':h(canonical(w)),'approvedBodySha256':h(canonical(b)),'localRoles':[x['role'] for x in w['messages']],'egressRoles':[x['role'] for x in b['messages']],'tools':[z['function']['name'] for z in b['tools']],'strictGate':True});return b
                b=wire(1);spliced=[o for v in e.events[estart:] if v['type']=='agent/inbox/spliced' for o in v['data']['inserted'] if o['id']==mid];need(len(spliced)==1 and spliced[0]['content']==[{'type':'text','text':question}],'SDK_PROMPT');status,media,bs=send(b);t['wires'][-1].update(httpStatus=status,media=media);call,answer=clean_response(status,media,bs);need(call is not None,'MODEL_DID_NOT_CHOOSE_TOOL');need(call['id'] not in calls and exact(call['args'],args),'MODEL_ARGUMENTS');calls.add(call['id']);cid=call['id'];t['callId']=cid;t['modelSelected']={'name':NAME,'arguments':call['args']}
                # Relay only the public function call actually emitted by the model. No direct tool RPC.
                f={'index':0,'id':cid,'type':'function','function':{'name':NAME,'arguments':json.dumps(call['args'],separators=(',',':'))}};e.reply(slot,chunks({'tool_calls':[f]},'tool_calls'))
                e.wait(lambda:len(e.wires)==slot+1 and any(v['type']=='tool/result' for v in e.events[estart:]));ev=e.events[estart:];tool_events=ordered(ev,('assistant/message','tool/call','tool/result'));need([v['type'] for v in tool_events]==['assistant/message','tool/call','tool/result'],'SDK_TOOL_CHAIN');am,tc,tr=[v['data'] for v in tool_events];block=am['message']['content'];src=am['message']['source'];need(am['step']==1 and src['kind']=='model' and src['provider']=='weyai' and src['model']=='deployment-chat' and len(block)==1 and block[0]['type']=='tool-call' and block[0]['id']==cid and block[0]['name']==NAME and exact(parse(block[0]['arguments']),args),'SDK_MODEL_CALL');need(tc['callId']==cid and tc['name']==NAME and exact(parse(tc['arguments']),args),'SDK_TOOL_CALL');m=tr['message'];need(m['role']=='tool' and m['isError'] is (not pos) and m['toolCallId']==cid and m['source']=={'kind':'tool','callId':cid} and len(m['content'])==1 and m['content'][0]['type']=='text','SDK_TOOL_RESULT');content=m['content'][0]['text'];result=parse(content) if pos else content;need(exact(result, (expect['total'] if label=='total' else expect['byRegion']) if pos else 'ACCESS_DENIED'),'ORACLE');audits=e.audits[astart:];verify_audit(audits,sid,cid,pos);t.update(audit=audits,nativeToolResult={'id':m['id'],'isError':m['isError'],'content':result},dataOpenAttempts=dict(Counter(a['file'] for a in audits if a['type']=='data-open')),dataReads=dict(Counter(a['file'] for a in audits if a['type']=='data-read')),sqlQueries=0)
                b=wire(2,call,content);status,media,bs=send(b);t['wires'][-1].update(httpStatus=status,media=media);again,answer=clean_response(status,media,bs);need(again is None,'MODEL_EXTRA_CALL');e.reply(slot+1,chunks({'content':answer},'stop'));e.wait(lambda:any(v['type']=='turn/end' for v in e.events[estart:]));e.request('session/wait',{'sessionId':sid});ev=e.events[estart:];chain=ordered(ev,('turn/start','step/start','assistant/message','tool/call','tool/result','step/end','turn/end'));types=[v['type'] for v in chain];t['sdkEvents']=[{k:v[k] for k in ('type','seq')} for v in chain];need(types==['turn/start','step/start','assistant/message','tool/call','tool/result','step/end','step/start','assistant/message','step/end','turn/end'],'SDK_END_CHAIN');need(all(v['data']['turn']==n for v in chain) and chain[-1]['data']['reason']=={'kind':'completed'},'SDK_END');am=chain[-3]['data'];msg=am['message'];need(am['step']==2 and msg['source']['kind']=='model' and msg['source']['provider']=='weyai' and msg['source']['model']=='deployment-chat' and msg['content']==[{'type':'text','text':answer}],'SDK_FINAL');t.update(answerSha256=h(answer),sdkAnswerId=msg['id'],providerAnswerEqualsSDK=True)
                need(exact(answer_value(answer),result) if pos else answer==content,'FINAL_ANSWER');t['verifiedAnswer']=result;t['completed']=True
                history=e.wires[-1]['messages']+[{'role':'assistant','content':answer}];checkpoint()
            e.request('shutdown',{});need(e.proc.wait(timeout=15)==0,'SDK_SHUTDOWN');r['outcome']='PASS'
    except Exception as exc:
        r['failure']=str(exc) if isinstance(exc,Gate) or (type(exc).__name__=='ProbeError' and re.fullmatch(r'[A-Z0-9_]{1,64}',str(exc))) else type(exc).__name__
    checkpoint();print(json.dumps({'mode':mode,'outcome':r['outcome'],'failure':r.get('failure'),'receipt':str(path.relative_to(QA.parent)),'providerAttempts':r['providerAttempts'],'localModelAttempts':r['localModelAttempts']},ensure_ascii=True),flush=True);return r,path

def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--live',action='store_true',help='One authorized positive only, after a fresh local preflight. No retries.');a=ap.parse_args()
    offline,path=run('offline')
    if offline['outcome']!='PASS':return 1
    if a.live:
        # Atomic claim tied to this QA approval. A failure/timeout never silently reopens the budget.
        claim=EVID/'t04-tool-dsh-live-budget-20261208';
        try:claim.mkdir()
        except FileExistsError:print('LIVE_BUDGET_ALREADY_CLAIMED');return 1
        save(claim/'claim.json',{'offlineReceipt':path.parent.name,'scope':'one total turn; two HTTPS attempts maximum; no fallback or retry'})
        live,_=run('live',offline);return int(live['outcome']!='PASS')
    return 0
if __name__=='__main__':sys.exit(main())
