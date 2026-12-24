"""Test-only model adapter for a disposable internal Docker network. No external inference."""
import json
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer


class Fixture(BaseHTTPRequestHandler):
    def log_message(self,format,*args):pass
    def do_POST(self):
        size=int(self.headers.get('Content-Length','0'))
        if not 0<size<=1048576:return self.send_error(400)
        body=json.loads(self.rfile.read(size))
        if self.path=='/v1/embeddings':
            texts=body['input'];count=len(texts) if isinstance(texts,list) else 1
            payload=dict(data=[dict(index=i,embedding=[1.0]+[0.0]*1023) for i in range(count)])
        elif self.path in ('/v1/chat/completions','/api/chat'):
            model=body.get('model')
            if model not in ('qwen2.5:1.5b','qwen3:4b'):return self.send_error(400)
            text='NODE-VERIFIED' if 'NODE-PROBE' in json.dumps(body['messages']) else 'NO-PROBE'
            # Echo only the latest synthetic probe. Reject a prompt contaminated by another actor.
            import re
            probes=re.findall(r'NODE-PROBE ([a-f0-9]{16}-[a-z0-9]+)',json.dumps(body['messages']))
            if probes:
                text='CROSS-ACTOR' if len({p[:16] for p in probes})>1 else 'NODE-VERIFIED '+probes[-1]
            if probes and probes[-1].endswith('-interrupt0'):
                import time
                with open('/tmp/inflight-count','a') as f:f.write('1')
                time.sleep(45)
            if 'BURST-B' in str(body['messages'][-1]):text='BURST-OK' if 'BURST-A' in str(body['messages'][-1]) else 'BURST-LOST'
            if 'VOICE53-CHECK' in str(body['messages'][-1]):text='## **进展**\n\n- 已经发了。\n\n- 明天再跟。'
            # The SDK may append a system reminder as a user row. Only recognize QA markers in the latest real turn.
            last=next((str(m) for m in reversed(body['messages']) if m.get('role')=='user' and any(k in str(m) for k in ('ASK-LIU','PASSIVE-LIU','NODE-PROBE','VOICE53-CHECK','BURST-'))),'')
            if 'ASK-LIU' in last:
                text='我先看了一下。\n\n小刘，帮我核对一下这个订单。' if '再查一次' in last else '小刘，帮我核对一下这个订单。'
                if '逗号点名' in last:text='我这边看过了，小刘，帮我核对一下这个订单。'
                if '同事的公开回复' in last and '37' in last and '帮我核对一下' in last:text='小黄，核对过了，订单是 37 件。'
            elif 'PASSIVE-LIU' in last:text='小刘昨天处理过了。'
            if body.get('stream'):
                # Never infer recall from a resumed SDK history or echo the question.
                rows=[json.dumps(m,ensure_ascii=False) for m in body['messages']]
                task=next((s for s in reversed(rows) if 'memos_context' not in s and any(x in s for x in ('海棠项目的验收代号','NODE-PROBE','ASK-LIU','请读取附件中的订单号'))),'')
                if '海棠项目的验收代号' in task:
                    hits=[(s,t) for s in rows for t in re.findall(r'HT[A-F0-9]{12}',s)]
                    if '请记住' in task and len(hits)==1:
                        phase,text='seed','已记录'
                    elif not hits:phase,text='absent','未读取到记忆'
                    elif len(hits)==1 and 'memos_context' in hits[0][0] and hits[0][1] not in task:
                        phase,text='memory-only',hits[0][1]
                    else:phase,text='history-or-mixed','历史上下文未隔离'
                    with open('/tmp/rc7-memory','a') as log:print(phase,file=log)
            message=dict(role='assistant',content=text)
            finish='stop'
            if body.get('stream') and body.get('tools'):
                rows=body['messages']
                at=next((i for i in reversed(range(len(rows))) if rows[i]['role']=='user' and ('NODE-PROBE' in str(rows[i]) or '请读取附件中的订单号' in str(rows[i]))),None)
                if at is not None and '请读取附件中的订单号' in str(rows[at]):
                    task=str(rows[at]);calls=[c for row in rows[at+1:] for c in row.get('tool_calls') or []]
                    schema={t['function']['name']:t['function']['parameters'] for t in body['tools']}
                    def tool(name,path,content=None):
                        props=schema[name]['properties'];field=next(k for k in ('filePath','file_path','path') if k in props)
                        args={field:path}
                        if content is not None:args['content']=content
                        return dict(role='assistant',tool_calls=[dict(index=0,id='rc7_'+name,type='function',function=dict(name=name,arguments=json.dumps(args)))])
                    print('QA native file turn',len(calls),[k for k in schema if k in ('read','write')],flush=True)
                    if not calls:
                        source=re.search(r'm-[0-9a-f-]{36}\.txt',task)
                        assert source and 'RC7-' not in task
                        message=tool('read',source.group());finish='tool_calls'
                    elif len(calls)==1 and calls[0]['function']['name']=='read':
                        result,=[str(m['content']) for m in rows[at+1:] if m['role']=='tool' and m.get('tool_call_id')==calls[0]['id']]
                        order=re.search(r'RC7-[a-f0-9]{24}',result)
                        if order:message=tool('write','result.txt',order.group());finish='tool_calls'
                        else:message=dict(role='assistant',content='QA_READ_FAILED')
                    elif [c['function']['name'] for c in calls]==['read','write']:
                        message=dict(role='assistant',content='result.txt')
                    else:message=dict(role='assistant',content='QA_TOOL_SEQUENCE_FAILED')
            # A recalled probe may also occur in a later MemOS notice. Use the explicit DM marker only.
            turns=[(i,match[1]) for i,m in enumerate(body['messages']) if m.get('role')=='user' and 'memos_context' not in str(m)
                   if (match:=re.search(r'私聊消息：REPO-PROBE (first|again|reduced)\b',str(m)))]
            if body.get('stream') and turns:
                available={t['function']['name'] for t in body.get('tools',[])}
                rows=body['messages'];start,phase=turns[-1]
                calls=[c for m in rows[start:] for c in m.get('tool_calls') or []]
                output=[str(m['content']) for m in rows[start:] if m['role']=='tool']
                print('REPO tools',sorted(available),'calls',len(calls),'skill read',any('REPO-SKILL-LOADED' in x for x in output),flush=True)
                print('REPO phase',phase,'editor result',output[2][:125] if len(output)>2 else '-',flush=True)
                def invoke(name,args):return dict(role='assistant',tool_calls=[dict(index=0,id='repo'+phase+str(start)+name+str(len(calls)),type='function',function=dict(name=name,arguments=json.dumps(args)))])
                if not {'skill','str_replace_editor','present'}<=available:message=dict(role='assistant',content='REPO-TOOLS-MISSING')
                elif not calls:message=invoke('skill',dict(name='weekly-report'));finish='tool_calls'
                elif len(calls)==1 and any('REPO-SKILL-LOADED' in x for x in output):
                    message=invoke('skill',dict(name='daily-review'));finish='tool_calls'
                elif len(calls)==2 and any('DAILY-LOADED' in x for x in output):
                    message=invoke('str_replace_editor',dict(command='create',path='/data/employee/files/repo-'+phase+'.txt',file_text='REPO-SKILL-LOADED'));finish='tool_calls'
                elif len(calls)==3:
                    message=invoke('present',dict(files=[dict(path='repo-'+phase+'.txt')]));finish='tool_calls'
                elif len(calls)==4:message=dict(role='assistant',content='REPO-EDITOR-FAILED' if 'Error:' in output[2] else 'REPO-VERIFIED')
                else:message=dict(role='assistant',content='REPO-SKILL-FAIL')
            if body.get('stream'):
                head=dict(id='chatcmpl-node20',model=model,object='chat.completion.chunk',created=1)
                packets=[dict(head,choices=[dict(index=0,delta=message,finish_reason=None)]),
                         dict(head,choices=[dict(index=0,delta={},finish_reason=finish)],usage=dict(prompt_tokens=5,completion_tokens=3,total_tokens=8))]
                data=(''.join('data: '+json.dumps(row)+'\n\n' for row in packets)+'data: [DONE]\n\n').encode()
                return self.reply(data,'text/event-stream')
            payload=dict(model=model,message=message,done=True,prompt_eval_count=5,eval_count=3,
                         choices=[dict(index=0,message=message,finish_reason='stop')],usage=dict(prompt_tokens=5,completion_tokens=3,total_tokens=8))
        else:return self.send_error(404)
        self.reply(json.dumps(payload).encode(),'application/json')

    def reply(self,data,mime):
        self.send_response(200);self.send_header('Content-Type',mime);self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)

if __name__=='__main__':ThreadingHTTPServer(('0.0.0.0',11434),Fixture).serve_forever()
