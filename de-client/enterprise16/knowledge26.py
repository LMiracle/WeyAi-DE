"""Owner-DM-only, opt-in library lookup. Never send conversation history or cache hits."""
import http.client
import json
import math
import re
import ssl
from urllib.parse import urlsplit

ORIGIN='https://kb.weytoken.com'
ID=re.compile(r'[A-Za-z0-9_.-]{1,128}')

class Denied(Exception):pass

def policy(path,tenant,employee):
    if isinstance(path,dict):return validate(path,tenant,employee)
    if path.is_symlink() or not path.is_file():raise Denied('未配置企业知识库授权。')
    with path.open('rb') as f:raw=f.read(8193)
    if len(raw)>8192:raise ValueError()
    return validate(json.loads(raw),tenant,employee)

def validate(cfg,tenant,employee):
    if not isinstance(cfg,dict) or set(cfg)-{'tenant','employee','org','user','provider','libraries'}:raise ValueError()
    if cfg.get('tenant')!=tenant or cfg.get('employee')!=employee:raise Denied('员工与企业授权不匹配。')
    libs=cfg.get('libraries')
    if not isinstance(libs,list) or not 1<=len(libs)<=100 or not all(isinstance(x,str) and ID.fullmatch(x) for x in [*libs,cfg.get('org'),cfg.get('user'),cfg.get('provider','default')]) or len(set(libs))!=len(libs):raise ValueError()
    return cfg

def lookup(path,tenant,employee,model,query,*,origin=ORIGIN,context=None):
    try:
        if not query.strip() or len(query)>1000:return '请输入 1 至 1000 字的知识库查询。'
        cfg=policy(path,tenant,employee)
        if not model.wey_token:raise Denied('此员工尚未绑定专属 WeyToken 密钥。')
        auth=model.headers['Authorization']
        if not re.fullmatch('Bearer [!-~]{8,4096}',auth):raise ValueError()
        u=urlsplit(origin)
        if origin!=ORIGIN and not (u.hostname=='127.0.0.1' and context is not None):raise ValueError()
        if not u.hostname or u.scheme!='https' or u.username or u.path or u.query or u.fragment:raise ValueError()
        headers={'Authorization':auth,'Content-Type':'application/json','Cache-Control':'no-store'}
        if cfg.get('provider'):headers['X-KB-Provider']=cfg['provider']
        def request(route,body=None):
            conn=http.client.HTTPSConnection(u.hostname,u.port,timeout=8,context=context or ssl.create_default_context())
            try:
                conn.request('GET' if body is None else 'POST','/agent/v1/'+route,None if body is None else json.dumps(body).encode(),headers)
                resp=conn.getresponse()
                if resp.status==401:raise Denied('员工密钥失效，请联系管理员。')
                if resp.status==403:raise Denied('当前员工无权访问指定知识库。')
                if resp.status!=200:raise Denied('知识库请求失败（HTTP %d）。'%resp.status)
                raw=resp.read(1048577)
                if len(raw)>1048576:raise ValueError()
                data=json.loads(raw)
                if not isinstance(data,dict):raise ValueError()
                return data
            finally:conn.close()
        def identity():
            me=request('me');org=me['org']
            if (org['org_id'],me['user']['user_id'])!=(cfg['org'],cfg['user']):raise Denied('知识库身份与授权不匹配。')
            if org['status']!='active' or org['engine_status']!='ready':raise Denied('知识库未启用或引擎未就绪。')
        identity()
        data=request('search',dict(query=query.strip(),library_ids=cfg['libraries'],top_k=3))
        hits=data['results'];count=data['libraries_searched']
        if type(count)!=int or count!=len(cfg['libraries']) or not isinstance(hits,list) or len(hits)>3:raise ValueError()
        lines=[]
        for hit in hits:
            if not isinstance(hit,dict) or hit['library_id'] not in cfg['libraries'] or not ID.fullmatch(hit['document_id']):raise ValueError()
            if hit['matched_on'] not in ('content','description','transcript') or type(hit['score']) not in (float,int) or not math.isfinite(hit['score']):raise ValueError()
            name,text=hit['document_name'],hit['content']
            if not all(isinstance(s,str) and s.strip() for s in (name,text)):raise ValueError()
            lines.append('【%s · %s】%s'%(' '.join(name.split())[:70],hit['document_id'],' '.join(text.split())[:180]))
        identity()
        if cfg!=policy(path,tenant,employee) or auth!=model.headers['Authorization']:raise Denied('授权已变化，请重新查询。')
        return '企业知识库摘录：'+'；'.join(lines) if lines else '授权库中没有匹配的资料。'
    except Denied as exc:return str(exc)
    except ssl.SSLCertVerificationError:return '知识库证书校验失败。'
    except TimeoutError:return '知识库请求超时。'
    except (OSError,http.client.HTTPException):return '知识库连接失败。'
    except (ValueError,TypeError,KeyError,OverflowError,RecursionError):return '知识库授权配置或返回内容校验失败。'
