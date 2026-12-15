"""One registered file, one current human session. Never pass a member token to the byte reader.
Requires trusted isolated mounts and an independently issued association; not a public service.
"""
from contextlib import closing
from hashlib import sha256
from pathlib import Path
import http.client,json,os,re,stat,subprocess,sys,time
sys.path.insert(0,str(Path(__file__).resolve().parent))

MAX_FILE=1024*1024
class Unavailable(Exception): pass

def need(v):
    if not v:raise Unavailable()
def canon(v):return json.dumps(v,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()
def sha(b):return sha256(b).hexdigest()
def ident(x):return type(x) is str and re.fullmatch('[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}',x)
def hex64(x):return type(x) is str and re.fullmatch('[a-f0-9]{64}',x)
def keys(x,s):return type(x) is dict and set(x)==set(s.split())
def unique(pairs):need(len(dict(pairs))==len(pairs));return dict(pairs)

def validate(req,ctx,a,g,now):
    need(keys(req,'room origin attachmentId') and ident(req['origin']) and ident(req['room']))
    need(keys(ctx,'scope profile owner computer') and keys(ctx['scope'],'tenant workspace employee instance room') and all(ident(v) for v in ctx['scope'].values()) and ident(ctx['owner']) and ident(ctx['computer']) and hex64(ctx['profile']))
    need(keys(a,'format scope profile im grant_sha256 session message file log_sha256') and a['format']=='de-member-file/1' and keys(g,'format scope grant_id session message file active issued expires log_sha256') and g['format']=='de-dsh-file-read/1' and g['active'] is True and all(type(v) is int for v in [now,g['issued'],g['expires']]) and g['issued']<=now<g['expires']<=g['issued']+300)
    need(a['scope']==ctx['scope']==g['scope'] and a['profile']==ctx['profile'] and a['grant_sha256']==sha(canon(g)) and all(a[k]==g[k] for k in ('file','session','message','log_sha256')) and ident(g['grant_id']) and ident(a['message']) and re.fullmatch('de-[a-f0-9]{24}',a['session']) and hex64(a['log_sha256']))
    f=g['file'];need(keys(f,'attachmentId name bytes') and type(f['bytes']) is int and 0<f['bytes']<=MAX_FILE and type(f['name']) is str and re.fullmatch('[A-Za-z0-9][A-Za-z0-9_.-]{0,95}',f['name']) and re.fullmatch('sha256:[a-f0-9]{64}',f['attachmentId']) and req['attachmentId']==f['attachmentId'])
    b=a['im'];need(keys(b,'room origin reply sequence owner employee computer workspace question_sha256 answer_sha256') and b['room']==ctx['scope']['room']==req['room'] and b['origin']==req['origin'] and ident(b['reply']) and b['reply']!=b['origin'] and type(b['sequence']) is int and b['sequence']>0 and b['owner']==ctx['owner'] and b['employee']==ctx['scope']['employee'] and b['workspace']==ctx['scope']['workspace'] and b['computer']==ctx['computer'] and all(hex64(b[k]) for k in ('question_sha256','answer_sha256')))

def bind_confirmed(intent,im,g,log,now):
    """Called by the trusted issuer, with its PRE-dispatch intent and native confirmation.
    Return binding data only. Do not issue a file grant or modify the control plane.
    """
    try:
        need(keys(intent,'format scope profile owner computer origin question_sha256 session file') and intent['format']=='de-member-file-intent/1');ctx={k:intent[k] for k in ('scope','profile','owner','computer')};need(intent['origin']==im['origin'] and intent['question_sha256']==im['question_sha256'] and intent['session']==g['session'] and canon(intent['file'])==canon(g['file']));need(type(log) is bytes and 0<len(log)<=1048576 and log.endswith(b'\n') and g['log_sha256']==sha(log));rr=log.splitlines();need(1<len(rr)<=512 and all(0<len(x)<=262144 for x in rr));head,*events=[json.loads(x.decode(),object_pairs_hook=unique) for x in rr];need(head['type']=='session' and head['version']==4 and head['id']==g['session'] and head['isSeeded'] is False and not head.get('parentSession') and not head.get('origin'));trace=[]
        for e in events:
            k=e['type'];d=e['data'];need(not k.startswith(('tool/','tool-call/','job/','subagent/')))
            if k=='turn/start':need(d['turn']==1);trace.append('start')
            if k=='user/message' and d['source']['kind']=='user':
                need(d['id']==g['message'] and d['role']=='user');blocks=d['content'];need(type(blocks) is list and len(blocks)==2 and keys(blocks[0],'type text') and blocks[0]['type']=='text' and sha(blocks[0]['text'].encode())==intent['question_sha256'] and canon(blocks[1])==canon(dict(type='file',attachment=g['file'])));trace.append('origin')
            if k=='assistant/message':
                m=d['message'];need(m['role']=='assistant' and len(m['content'])==1 and keys(m['content'][0],'type text') and m['content'][0]['type']=='text' and sha(m['content'][0]['text'].encode())==im['answer_sha256']);trace.append('reply')
            if k=='turn/end':need(d['turn']==1 and d['reason']['kind']=='completed');trace.append('end')
        need(trace==['start','origin','reply','end']);a=dict(format='de-member-file/1',scope=ctx['scope'],profile=ctx['profile'],im=im,grant_sha256=sha(canon(g)),**{k:g[k] for k in ('session','message','file','log_sha256')});validate(dict(origin=im['origin'],room=im['room'],attachmentId=g['file']['attachmentId']),ctx,a,g,now);return json.loads(canon(a))
    except Exception:raise Unavailable() from None

def release(req,authority,observe,read_file,clock):
    try:
        ctx,a,g=authority();validate(req,ctx,a,g,clock());stamp=canon([ctx,a,g]);basis=canon(a['im']);need(canon(observe(req['origin']))==basis)
        data=read_file(a);need(type(data) is bytes and len(data)==a['file']['bytes'] and 'sha256:'+sha(data)==req['attachmentId'])
        need(canon(observe(req['origin']))==basis);ctx,a,g=authority();validate(req,ctx,a,g,clock());need(canon([ctx,a,g])==stamp);return data
    except Exception:raise Unavailable() from None

def admin_json(p):
    p=Path(p);need(p.resolve(strict=True)==p and os.statvfs(p).f_flag&os.ST_RDONLY);fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as f:
        s=os.fstat(f.fileno());need(stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_nlink==1 and not s.st_mode&0o022 and 0<s.st_size<=8192);raw=f.read(8193);need(len(raw)==s.st_size);return json.loads(raw.decode(),object_pairs_hook=unique)

def main():
    import tenant_worker
    need(sys.platform=='linux' and os.getuid()==os.geteuid()!=0 and len(sys.argv)==1)
    for n in ('/seat','/svc','/copy','/node'):
        p=Path(n);need(p.resolve(strict=True)==p and os.statvfs(p).f_flag&os.ST_RDONLY)
    seat=Path('/seat');need(seat.stat().st_uid==0 and not seat.stat().st_mode&0o022);reg=admin_json(seat/'registration.json');need(keys(reg,'target revision public digest computer room im_base'));target=reg['target'];need(keys(target,'tenant workspace employee instance host') and all(ident(v) for v in target.values()));scope={k:target[k] for k in ('tenant','workspace','employee','instance')}|dict(room=reg['room']);need(admin_json(seat/'binding.json')==scope);url=re.fullmatch(r'http://127\.0\.0\.1:([1-9][0-9]{0,4})',reg['im_base']);need(url and int(url[1])<=65535)
    buf=sys.stdin.buffer.read(4097);need(0<len(buf)<=4096);request=json.loads(buf.decode(),object_pairs_hook=unique);need(keys(request,'room origin attachmentId member_session'));token=request.pop('member_session');need(type(token) is str and re.fullmatch('[A-Za-z0-9._~-]{20,2048}',token))
    def authority():
        need(admin_json(seat/'registration.json')==reg and admin_json(seat/'binding.json')==scope);owner=tenant_worker.active_profile(reg)['owner'];return dict(scope=scope,profile=reg['digest'],computer=reg['computer'],owner=owner),admin_json(seat/'association.json'),admin_json(seat/'grant.json')
    def observe(origin):
        with closing(http.client.HTTPConnection('127.0.0.1',int(url[1]),timeout=4)) as c:
            c.request('GET','/api/de-retained-dm/'+reg['room']+'/'+origin,headers={'Authorization':'Bearer '+token,'X-Company-Id':target['workspace'],'Cache-Control':'no-store'})
            with c.getresponse() as r:
                need(r.status==200 and r.getheader('Content-Type','').split(';')[0]=='application/json');raw=r.read(2049);need(len(raw)<=2048);return json.loads(raw.decode(),object_pairs_hook=unique)
    def read_file(a):
        # Trusted fixed helper, no member frame or credentials in child argv, stdin or env.
        z=subprocess.run(['/node','/svc/member-file-bytes.mjs'],stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,env={'PATH':'/usr/bin:/bin','HOME':'/nonexistent','LANG':'C.UTF-8'},cwd='/',timeout=10);need(z.returncode==0 and len(z.stdout)<=MAX_FILE);return z.stdout
    return release(request,authority,observe,read_file,lambda:int(time.time()))
if __name__=='__main__':
    try:data=main()
    except Exception:sys.exit(2)
    sys.stdout.buffer.write(data)
