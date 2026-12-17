"""Real DSH test: isolated container, only synthetic file data and public tool schemas leave host."""
import sys,os,json,secrets,subprocess,base64,re
from pathlib import Path
ROOT=Path('/') if '--child' in sys.argv else Path(__file__).resolve().parents[3]
MODEL='gpt-6.2-sol'
TASK='帮我看看当前工作目录里的销售资料，汇总本期各区净销售额（销售额减退款），找出表现最差的区域。结合跟进记录说明可能原因和建议，不要把推测当事实。请在当前目录保存一份 Markdown 报告，回复我文件名、最差区域和净额。'

def child():
    sys.path.insert(0,'/app/runtime16')
    from runtime16 import Runtime,config
    from http.server import HTTPServer,BaseHTTPRequestHandler
    import threading
    work=Path('/tmp/job');work.mkdir();rng=secrets.SystemRandom()
    regions=['东区','南区','北区'];rng.shuffle(regions)
    causes=['物流延期','客户预算冻结','缺货']
    rng.shuffle(causes)
    totals={};fixtures={};parts=[[],[]]
    for i,region in enumerate(regions):
        totals[region]=0
        for j,batch in enumerate(parts):
            amount=500+i*125+rng.randrange(50);refund=rng.randrange(10,60)
            batch.append(f'{region},{amount},{refund}');totals[region]+=amount-refund
    for batch in parts:
        rng.shuffle(batch);fixtures['订单-'+secrets.token_hex(3)+'.csv']='区域,销售额,退款\n'+'\n'.join(batch)+'\n'
    fixtures['走访-'+secrets.token_hex(3)+'.txt']='\n'.join(sorted(f'{r}：{c}，部分订单推迟签约。' for r,c in zip(regions,causes)))
    for name,text in fixtures.items():(work/name).write_text(text)
    lowest=min(totals,key=totals.__getitem__);reason=causes[regions.index(lowest)]
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,format,*args):pass
        def do_POST(self):
            body=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            print(json.dumps(body),flush=True)
            packet=base64.b64decode(input(),validate=True)
            self.send_response(200);self.send_header('Content-Type','text/event-stream');self.end_headers();self.wfile.write(packet)
    with HTTPServer(('127.0.0.1',0),Handler) as server:
        threading.Thread(target=server.serve_forever,daemon=True).start()
        r=Runtime(Path('/tmp/home'),work,config('你是小夏，使用中文回答。','http://127.0.0.1:'+str(server.server_port)+'/v1',MODEL,['tool-fs','tool-fs-search']),MODEL)
        try:
            answer=r.prompt('de-'+secrets.token_hex(12),TASK)
            calls=[d['name'] for _,kind,d in r.events if kind=='tool/call']
            paths=list(work.glob('*.md'));md=paths[0].read_text() if len(paths)==1 else ''
            def clean(x):return re.sub(r'[,，*` ]','',x)
            def row_ok(region,amount):return any(region in line and str(amount) in clean(line) for line in md.splitlines())
            report=dict(runtime=r.info['name'],calls=calls,errors=sum(bool(d['message'].get('isError')) for _,k,d in r.events if k=='tool/result'),
                original=all((work/k).read_text()==v for k,v in fixtures.items()),file=bool(md) and all(row_ok(k,v) for k,v in totals.items()) and reason in md,
                reply=bool(md) and lowest in answer and str(totals[lowest]) in clean(answer) and paths[0].name in answer,
                totals=totals,lowest=lowest,reason=reason,document=md[:3000],answer=answer[:500],filename=paths[0].name if md else '')
            r.rpc('shutdown',{});print(json.dumps(dict(report=report)),flush=True)
        finally:r.close()

def main():
    sys.path[:0]=[str(ROOT/'demo'),str(ROOT/'qa/spikes/server-model')]
    import live_provider as lp,live_endpoint as ep
    path,key=lp._config(ROOT);assert lp._PIN==MODEL
    cmd=['docker','run','--rm','-i','--network=none','--read-only','--cap-drop=ALL','--security-opt=no-new-privileges','--tmpfs','/tmp:mode=1777,noexec,size=256m','--pids-limit=128','-v',str(Path(__file__).resolve())+':/probe.py:ro','--entrypoint','/usr/bin/python3','weyai-de16-worker:solqa','-B','/probe.py','--child']
    with subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE) as p:
        try:
            assert p.stdout and p.stdin
            count=0
            for line in p.stdout:
                body=json.loads(line)
                if 'report' in body:
                    result=body['report'];print(json.dumps(result,ensure_ascii=False),flush=True)
                    assert p.wait(15)==0 and all(result[k] for k in ('original','file','reply')) and 'read' in result['calls'] and 'write' in result['calls']
                    print('PASS',MODEL,count);return
                assert count<8 and body['model']==MODEL and body['stream']
                tools=[t for t in body['tools'] if t['function']['name'] in ('read','write','edit','glob','grep','list')]
                assert {'read','write'}<={t['function']['name'] for t in tools}
                messages=[dict(role='user',content=TASK)]
                for row in body['messages']:
                    if row['role']=='assistant' and row.get('tool_calls'):
                        messages.append(dict(role='assistant',content=None,tool_calls=row['tool_calls']))
                    if row['role']=='tool':
                        text=row['content'];assert isinstance(text,str) and len(text)<3600 and '/proc/' not in text and '/data/' not in text
                        if re.search(r'/(?:etc|opt|app|home|run|usr|sys|root)/',text):raise ValueError('OUT_OF_SCOPE')
                        messages.append(dict(role='tool',tool_call_id=row['tool_call_id'],content=text.replace('/tmp/job/','')))
                count+=1;print('request',count,'tools',[t['function']['name'] for t in tools],'messages',len(messages),flush=True)
                status,kind,data=ep.send((lp._HOST,443,path,key,MODEL),dict(messages=messages,tools=tools,stream=True,store=False,max_tokens=768,stream_options={'include_usage':True}))
                assert kind=='text/event-stream',kind
                for chunk in data.splitlines():
                    if chunk.startswith(b'data: {'):
                        usage=json.loads(chunk[6:]).get('usage')
                        if usage:print('tokens',usage.get('prompt_tokens'),usage.get('completion_tokens'),flush=True)
                p.stdin.write(base64.b64encode(data)+b'\n');p.stdin.flush()
            raise RuntimeError('DSH_EXIT')
        finally:
            p.stdin.close()
            if p.poll() is None:
                try:p.wait(8)
                except subprocess.TimeoutExpired:p.kill()
if __name__=='__main__':child() if '--child' in sys.argv else main()