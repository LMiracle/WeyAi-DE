"""One org-A QA endpoint, secrets loaded on the host only. No redirect or request logging."""
import http.client
import json
from pathlib import Path
import re
import secrets
import ssl
import sys
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[3]
NAMES = ('WEY_DE_TEST_LLM_MODEL_URL','WEY_DE_TEST_LLM_MODEL_API_KEY','WEY_DE_TEST_LLM_MODEL')

class ProbeError(Exception):
    """A fixed safe diagnostic, no provider content or credential."""

def config():
    from dotenv import dotenv_values
    p = ROOT/'.env.test.local'
    if p.is_symlink() or p.resolve().parent != ROOT.resolve(): raise ProbeError('CONFIG_SCOPE')
    if not p.is_file(): raise ProbeError('CONFIG_NOT_FOUND')
    # Never source shell code, expand variables, or add dotenv data to process env.
    data = dotenv_values(stream=__import__('io').StringIO(''.join(line for line in p.read_text(encoding='utf-8-sig').splitlines(keepends=True) if any(re.match(r'^\s*(?:export\s+)?'+n+r'\s*=',line) for n in NAMES))),interpolate=False)
    v = [data.get(k) for k in NAMES]
    if not all(isinstance(x,str) and x.strip() and not any(ord(c)<32 for c in x) for x in v):raise ProbeError('CONFIG_INVALID')
    url,key,model = v
    loc=urlsplit(url)
    if loc.scheme!='https' or not loc.hostname or loc.username or loc.password or loc.query or loc.fragment:raise ProbeError('HTTPS_BASE_REQUIRED')
    path=loc.path.rstrip('/')
    if path.endswith('/models'): path=path[:-len('/models')]+'/chat/completions'
    elif path.endswith('/chat/completions'): pass
    elif path.endswith('/v1'): path+='/chat/completions'
    elif not path: path='/v1/chat/completions'
    else: raise ProbeError('UNRECOGNIZED_ENDPOINT_SHAPE')
    return loc.hostname,loc.port or 443,path,key,model

def send(configured,body):
    host,port,path,key,model=configured
    body={**body,'model':model}
    conn=http.client.HTTPSConnection(host,port,context=ssl.create_default_context(),timeout=60)
    try:
        conn.request('POST',path,body=json.dumps(body,ensure_ascii=True).encode(),headers={'Authorization':'Bearer '+key,'Content-Type':'application/json','Accept':'text/event-stream' if body.get('stream') else 'application/json','User-Agent':'WeyAi-DE-T03/1'})
        r=conn.getresponse();status=r.status
        if status!=200: raise ProbeError('UPSTREAM_HTTP_'+str(status))
        content_type=r.getheader('Content-Type','').split(';')[0].lower(); data=r.read(2_000_001)
        if len(data)>2_000_000: raise ProbeError('RESPONSE_TOO_LARGE')
        return status,content_type,data
    except ProbeError:raise
    except Exception as exc:raise ProbeError('TRANSPORT_'+type(exc).__name__) from None
    finally:conn.close()

def main():
    cfg=config();nonce=secrets.token_hex(8);marker='DE-'+nonce
    status,kind,body=send(cfg,{'messages':[{'role':'user','content':'Reply with only '+marker+'.'}],'stream':False,'max_tokens':256})
    if kind!='application/json':raise ProbeError('UNEXPECTED_MEDIA')
    try:choice=json.loads(body)['choices'][0];ok=choice['message']['content'].strip()==marker and choice.get('finish_reason')=='stop'
    except (KeyError,IndexError,AttributeError,TypeError,ValueError):raise ProbeError('RESPONSE_SCHEMA') from None
    print(json.dumps({'scope':'direct-configured-model-only','org_fixture':'A','http':status,'fresh_marker_exact':ok,'not_truncated':choice.get('finish_reason')=='stop','model_requests':1,'im_verified':False,'dsh_verified':False}))
    return 0 if ok else 1
if __name__=='__main__':
    try:sys.exit(main())
    except ProbeError as e:print(json.dumps({'scope':'direct-configured-model-only','failure':str(e)}));sys.exit(1)
    except Exception as e:print(json.dumps({'scope':'direct-configured-model-only','failure':type(e).__name__}));sys.exit(1)
