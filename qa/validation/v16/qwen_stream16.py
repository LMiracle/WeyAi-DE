import sys,json,http.client
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[3]/'de-server/sales'))
import sales_model
with sales_model.local() as model:
    for suffix in ['', '\n/no_think']:
        conn=http.client.HTTPConnection('127.0.0.1',model.port,timeout=100)
        body=dict(model='qwen3:4b',temperature=0,reasoning_effort='none',stream=True,max_tokens=512,messages=[dict(role='system',content='Employee archive: my manager is JUNIPER.'),dict(role='user',content='What is the name of your manager? Only reply with their name.'+suffix)])
        conn.request('POST','/v1/chat/completions',json.dumps(body),{'Content-Type':'application/json'});r=conn.getresponse();assert r.status==200
        cols={}
        for row in r:
            if row.startswith(b'data: {'):
                for c in json.loads(row[6:]).get('choices',[]):
                    for k,v in c['delta'].items():
                        if isinstance(v,str):cols[k]=cols.get(k,'')+v
        text=cols.get('content','');print(bool(suffix),{k:len(v) for k,v in cols.items()},'exact',text.strip()=='JUNIPER','end-marker','</think>' in text);conn.close()
