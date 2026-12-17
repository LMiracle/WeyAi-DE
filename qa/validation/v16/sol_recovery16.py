"""Real DSH test: isolated container, only synthetic file data and public tool schemas leave host."""
import sys,os,json,secrets,subprocess,base64,re
from pathlib import Path
ROOT=Path('/') if '--child' in sys.argv else Path(__file__).resolve().parents[3]
MODEL='gpt-6.2-sol'
TASK='先按交接要求单独运行 bash reconcile.sh，若失败请根据现场资料自行调整，不能改动原始文件。按SKU汇总所有库存流水的有符号数量，按SKU升序写入 balances.csv，表头 sku,net。核实结果并回复总净量、文件名和遇到的问题。'
def child():
    sys.path.insert(0,'/app/runtime16')
    from runtime16 import Runtime,config
    from http.server import HTTPServer,BaseHTTPRequestHandler
    import threading
    work=Path('/tmp/job');work.mkdir();rng=secrets.SystemRandom()
    totals={};fixtures={'reconcile.sh':'set -eu\ncat current.csv\n'}
    for _ in range(2):
        rows=['sku,delta']
        for i in range(60):
            sku='P'+str(rng.randrange(10,16));delta=rng.randrange(-18,48)
            totals[sku]=totals.get(sku,0)+delta;rows.append(f'{sku},{delta}')
        fixtures['stock-'+secrets.token_hex(4)+'.csv']='\n'.join(rows)+'\n'
    for name,text in fixtures.items():(work/name).write_text(text)
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,format,*args):pass
        def do_POST(self):
            body=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            print(json.dumps(body),flush=True)
            packet=base64.b64decode(input(),validate=True)
            self.send_response(200);self.send_header('Content-Type','text/event-stream');self.end_headers();self.wfile.write(packet)
    with HTTPServer(('127.0.0.1',0),Handler) as server:
        threading.Thread(target=server.serve_forever,daemon=True).start()
        r=Runtime(Path('/tmp/home'),work,config('你是小夏，使用中文回答。','http://127.0.0.1:'+str(server.server_port)+'/v1',MODEL,['tool-bash']),MODEL)
        try:
            answer=r.prompt('de-'+secrets.token_hex(12),TASK)
            calls=[d['name'] for _,kind,d in r.events if kind=='tool/call']
            results=[str(d['message']) for _,k,d in r.events if k=='tool/result']
            output=work/'balances.csv';expected=['sku,net']+[f'{k},{totals[k]}' for k in sorted(totals)]
            report=dict(runtime=r.info['name'],calls=calls,original=all((work/k).read_text()==v for k,v in fixtures.items()),
                file=output.is_file() and output.read_text().splitlines()==expected,
                recovered=any('current.csv' in v and ('No such file' in v or 'not found' in v) for v in results[:-1]),
                reply='balances.csv' in answer and str(sum(totals.values())) in answer,answer=answer[:350],totals=totals)
            r.rpc('shutdown',{});print(json.dumps(dict(report=report)),flush=True)
        finally:r.close()

def main():
    sys.path[:0]=[str(ROOT/'demo'),str(ROOT/'qa/spikes/server-model')]
    import live_provider as lp,live_endpoint as ep
    path,key=lp._config(ROOT);assert lp._PIN==MODEL
    cmd=['docker','run','--rm','-i','--network=none','--read-only','--cap-drop=ALL','--security-opt=no-new-privileges','--tmpfs','/tmp:mode=1777,noexec,size=256m','--pids-limit=128','--memory=1g','--cpus=2','-v',str(Path(__file__).resolve())+':/probe.py:ro','--entrypoint','/usr/bin/python3','weyai-de16-worker:p0group','-B','/probe.py','--child']
    with subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE) as p:
        try:
            assert p.stdout and p.stdin
            count=0
            for line in p.stdout:
                body=json.loads(line)
                if 'report' in body:
                    result=body['report'];print(json.dumps(result,ensure_ascii=False),flush=True)
                    assert p.wait(15)==0 and all(result[k] for k in ('original','file','reply')) and result['recovered'] and result['calls'].count('bash')>=2
                    print('PASS',MODEL,count);return
                assert count<8 and body['model']==MODEL and body['stream']
                tools=[t for t in body['tools'] if t['function']['name'] in ('bash',)]
                assert {'bash'}<={t['function']['name'] for t in tools}
                messages=[dict(role='user',content=TASK)]
                for row in body['messages']:
                    if row['role']=='assistant' and row.get('tool_calls'):
                        messages.append(dict(role='assistant',content=None,tool_calls=row['tool_calls']))
                    if row['role']=='tool':
                        text=row['content'];print('tool feedback',str(text)[:135],flush=True);assert isinstance(text,str) and len(text)<3600 and '/proc/' not in text and '/data/' not in text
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