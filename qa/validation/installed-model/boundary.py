"""A-02 single-use QA boundary: serialize only a synthetic question and fixed public format."""
import json, os, re
from datetime import datetime, timezone

class Gate(ValueError): pass

def need(ok,code):
    if not ok: raise Gate(code)

def sample(n):
    need(isinstance(n,str) and re.fullmatch('[0-9a-f]{16}',n),'RUN_ID')
    return f'请汇总两笔合成金额：{int(n[:3],16)+10}元和{int(n[3:6],16)+20}元，只返回合计。'

def oracle(n): return f'合计{int(n[:3],16)+int(n[3:6],16)+30}元。'

def project(e,n):
    need(type(e) is dict and set(e)=={'event','text','requestSha'} and e['event']=='model-input' and e['text']==sample(n) and isinstance(e['requestSha'],str) and re.fullmatch('[a-f0-9]{64}',e['requestSha']),'UNAPPROVED_INPUT')
    return {'messages':[{'role':'system','content':'输出格式严格为：合计N元。将 N 换为十进制整数，不要空格或解释。'},{'role':'user','content':e['text']}], 'stream':False,'max_tokens':256}

def public_answer(kind,raw):
    need(kind=='application/json' and 0<len(raw)<=2_000_000,'UPSTREAM_MEDIA')
    try:
        choices=json.loads(raw)['choices'];need(type(choices) is list and len(choices)==1,'UPSTREAM_CHOICES'); c=choices[0];m=c['message'];t=m['content']
        need(c['finish_reason']=='stop' and m.get('role')=='assistant' and not any(m.get(k) for k in ('tool_calls','function_call','refusal')),'UPSTREAM_INCOMPLETE')
        need(isinstance(t,str) and re.fullmatch(r'合计[0-9]{1,5}元。',t),'PUBLIC_FORMAT');return t
    except (KeyError,IndexError,TypeError,UnicodeError,json.JSONDecodeError): raise Gate('UPSTREAM_SCHEMA') from None

def claim(path,n,body_hash):
    with path.open('x',encoding='ascii') as f:
        json.dump(dict(purpose='A-02 one external POST; no retries',nonce=n,body_sha256=body_hash,utc=datetime.now(timezone.utc).isoformat()),f);f.flush();os.fsync(f.fileno())
