"""Two simultaneous prompts in ONE DSH runtime, pre-projection full-wire check, reverse completion."""
import base64, concurrent.futures, json, queue, re, runpy, threading, time
from pathlib import Path
HERE=Path(__file__).resolve().parent
H=runpy.run_path(str(HERE/'host_runtime.py'));B=runpy.run_path(str(HERE/'bounds.py'));P=runpy.run_path(str(HERE.parent/'server-model/live_endpoint.py'));need=B['need']

def exchange(cfg,prompt):
    tick=time.monotonic_ns();status,media,data=P['send'](cfg,{'messages':[{'role':'system','content':H['PERSONA']},{'role':'user','content':prompt}],'stream':True,'max_tokens':256});end=time.monotonic_ns();need((status,media)==(200,'text/event-stream') and cfg[3].encode() not in data,'http_shape');pieces=[];stop=False;done=False
    for line in data.splitlines():
        if not line.startswith(b'data:'):continue
        chunk=line[5:].strip()
        if chunk==b'[DONE]':done=True;continue
        for c in json.loads(chunk).get('choices',[]):
            if c.get('index',0)!=0:continue
            delta=c.get('delta',{});need(not delta.get('tool_calls') and not delta.get('function_call'),'unexpected_tool');pieces.append(delta.get('content') or '');stop|=c.get('finish_reason')=='stop'
    answer=''.join(pieces).strip();need(done and stop and answer==prompt.split()[-1][:-1],'provider_answer');return data,tick,end

def turns(inputs,gate_only=False):
    table=B['bind'](inputs);ids=list(table);expected={s:r['text'].split()[-1][:-1] for s,r in table.items()};wire_seen={};prompt_order=[];durable={s:[] for s in ids};answers={};ends={};inbox={};responses={};commands={};q=queue.Queue();next_id=0;phase='boot';attempts=0;finished=False
    with H['host']() as (proc,out):
        def reader(stream,kind):
            for raw in stream:
                if kind=='http':
                    if raw.startswith(b'DE_QA_REQUEST '):
                        _,sid,encoded=raw.split(maxsplit=2);q.put(('http',(sid.decode('ascii'),encoded.strip())))
                else:
                    try:r=json.loads(raw)
                    except ValueError:continue
                    q.put(('sdk',r))
            if kind=='sdk':q.put(('eof',None))
        for stream,mode in [(proc.stderr,'http'),(proc.stdout,'sdk')]:threading.Thread(target=reader,args=(stream,mode),daemon=True).start()
        def call(method,args):
            nonlocal next_id
            next_id+=1;commands[next_id]=method;proc.stdin.write((json.dumps({'jsonrpc':'2.0','id':next_id,'method':method,'params':args})+'\n').encode());proc.stdin.flush();return next_id
        def pump(test,seconds):
            end=time.monotonic()+seconds
            while not test():
                try:kind,m=q.get(timeout=max(.01,end-time.monotonic()))
                except queue.Empty:raise ValueError('timeout_'+phase) from None
                need(time.monotonic()<end,'timeout_'+phase);need(kind!='eof','early_exit_'+phase)
                if kind=='http':
                    sid,encoded=m;need(sid not in wire_seen and len(encoded)<100000,'unexpected_or_duplicate_request');raw=json.loads(base64.b64decode(encoded,validate=True));wire_seen[sid]=B['inspect'](table,sid,raw);continue
                if 'id' in m:
                    need(m['id'] in commands and 'error' not in m,'sdk_error_'+commands.get(m['id'],'unknown'));responses[m['id']]=m['result'];continue
                if m.get('method')!='session.event':continue
                par=m['params'];sid=par['sessionId'];need(sid in table,'unexpected_notification_session');ev=par['event'];d=ev.get('data',{});other=next(x for x in ids if x!=sid)
                need(expected[other] not in json.dumps(ev,ensure_ascii=False),'foreign_marker_in_dsh_event');t=ev['type']
                if t=='agent/inbox/spliced':durable[sid].extend(v.get('id') for v in d.get('inserted',[]))
                if t=='assistant/message':answers[sid]=''.join(b.get('text','') for b in d['message']['content'] if b['type']=='text').strip()
                if t=='turn/end':
                    reason=d['reason']['kind'];need(reason=='completed','turn_ended_'+str(reason));need(sid not in ends,'duplicate_end');ends[sid]=reason
        def release(sid,data):
            p=out/(sid+'.part');p.write_bytes(data);p.replace(out/(sid+'.sse'))
        try:
            phase='initialize'; i=call('initialize',{'cwd':'/tmp/home','provider':'weyai','model':'deployment-chat','maxTokens':256});pump(lambda:i in responses,15);need(responses[i]['serverInfo']['name']=='deepseek-harness-sdk-runtime','init_identity')
            phase='both_inflight';pids={}
            for sid in ids:
                pids[sid]=call('session/prompt',{'sessionId':sid,'contentBlocks':[{'type':'text','text':table[sid]['text']}]});prompt_order.append(sid)
            pump(lambda:len(wire_seen)==2 and all(idx in responses for idx in pids.values()),25)
            for sid,idx in pids.items():inbox[sid]=responses[idx]['messageId']
            need(len(set(inbox.values()))==2 and all(inbox[s] in durable[s] for s in ids),'enqueue_correlation');need(not ends and not answers,'not_concurrent')
            if gate_only:return {'preprojection':'both_clean','differentEnqueues':True,'twoSimultaneousPending':True,'requestsToProvider':0}
            phase='real_model';cfg=P['config']();attempts=2
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                futures={s:pool.submit(exchange,cfg,wire_seen[s]) for s in ids};outcomes={s:f.result() for s,f in futures.items()}
            overlap=min(v[2] for v in outcomes.values())-max(v[1] for v in outcomes.values());need(overlap>0,'model_requests_did_not_overlap')
            for sid in reversed(prompt_order):
                phase='release_'+str(len(ends)+1);release(sid,outcomes[sid][0]);pump(lambda:sid in ends,18);need(answers.get(sid)==expected[sid],'dsh_answer')
            need(list(ends)==list(reversed(ids)),'completion_order');phase='wait';ws=[call('session/wait',{'sessionId':s}) for s in ids];pump(lambda:all(i in responses for i in ws),12);phase='shutdown';i=call('shutdown',{});pump(lambda:i in responses,12);need(proc.wait(timeout=14)==0,'runtime_exit');finished=True
        except Exception as err:
            code=str(err) if type(err) is ValueError or isinstance(err,P['ProbeError']) else type(err).__name__; safe=code if re.fullmatch('[A-Za-z0-9_-]{1,100}',code) else type(err).__name__;raise ValueError(f'{phase}:{safe}:raw_frames={len(wire_seen)}:provider_attempts={attempts}') from None
        finally:
            if not finished:
                for s in ids:
                    if not (out/(s+'.sse')).exists():release(s,b'')
        proof={'oneRuntimeInitialize':sum(m=='initialize' for m in commands.values())==1,'twoPendingBeforeAnyModelReply':True,'providerRequests':len(outcomes),'http200':[True for _ in outcomes],'modelRequestOverlapMs':round(overlap/1e6,2),'issued':ids,'completed':list(ends),'turns':[]}
        for s in ends:
            r=table[s];proof['turns'].append({'session':s,'org_id':r['org_id'],'employee':r['employee'],'author':r['author'],'conversation':r['conversation'],'message_id':r['message_id'],'sdk_message_id':inbox[s],'preprojectionOtherMarkerAbsent':True,'otherMarkerAbsentFromSessionEvents':True,'dshFinalMatchesModel':True,'finish':ends[s]})
        return [{'conversation':table[s]['conversation'],'message_id':table[s]['message_id'],'answer':answers[s]} for s in ends],proof
