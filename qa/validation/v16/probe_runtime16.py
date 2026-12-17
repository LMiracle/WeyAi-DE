from runtime16 import Runtime,config,Path
import sys,secrets
model='qwen2.5:1.5b'
work=Path('/tmp/job'); work.mkdir()
value=secrets.token_hex(6)
(work/'note.txt').write_text(value)
from local_provider import local_provider
requests=[]
def reserve():
    if len(requests)>=8:raise ValueError('MODEL_LIMIT')
    requests.append(None);print('request',len(requests),flush=True);return len(requests)-1
def receipt(mid,a,b):requests[mid]=(a,b);print('receipt',a,b,flush=True)
endpoint='http://host.docker.internal:'+ (sys.argv[2] if '--live' in sys.argv else '19802')
with local_provider(endpoint,model,reserve,receipt) as server:
    r=Runtime(Path('/tmp/home'),work,config('你是小夏，使用中文回答。',server.url,model),model)
    try:
        print('READY',r.info,flush=True)
        if '--live' in sys.argv:
            answer=r.prompt('de-'+secrets.token_hex(12),'请先调用 read 读取 note.txt，再调用 write 创建 result.txt，content 为刚读到的原文。成功后停止调用并回复原文。')
            assert value in answer and (work/'result.txt').read_text().strip()==value
            print('PASS',answer)
        r.rpc('shutdown',{});assert r.p.wait(10)==0
    finally:
        print('tools',[(k,d.get('name'),d.get('message',{}).get('isError')) for _,k,d in r.events if k.startswith('tool/')]);print('end',[str(d.get('reason'))[:550] for _,k,d in r.events if k=='turn/end']);print('usage',requests,'fault',server.fault,'events',[k for _,k,_ in r.events][:30]);r.close()
