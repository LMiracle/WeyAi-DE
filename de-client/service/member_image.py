"""Member-only normalized image release. This is not an upload API, thumbnailer or chat tool."""
from pathlib import Path
from contextlib import closing
import http.client,json,os,re,subprocess,sys,time
sys.path.insert(0,str(Path(__file__).resolve().parent))
from member_file import Unavailable,need,keys,ident,hex64,canon,sha,unique,admin_json,MAX_FILE


def ref_ok(r):
    required={'attachmentId','mediaType','bytes','width','height'}
    need(type(r) is dict and required<=set(r)<=required|{'originalDimensions','name'} and re.fullmatch('sha256:[a-f0-9]{64}',r['attachmentId']) and r['mediaType'] in ('image/png','image/jpeg','image/webp'))
    need(type(r['bytes']) is int and 0<r['bytes']<=MAX_FILE and all(type(r[k]) is int and 0<r[k]<=4096 for k in ('width','height')))
    if 'originalDimensions' in r:
        d=r['originalDimensions'];need(keys(d,'width height') and all(type(d[k]) is int and r[k]<=d[k]<=4096 for k in ('width','height')))
    if 'name' in r:need(type(r['name']) is str and re.fullmatch('[A-Za-z0-9][A-Za-z0-9_.-]{0,95}',r['name']))


def validate(req,ctx,a,g,now):
    need(keys(req,'room origin representation attachmentId') and req['representation']=='normalized' and ident(req['origin']) and ident(req['room']))
    need(keys(ctx,'scope profile computer owner') and keys(ctx['scope'],'tenant workspace employee instance room') and all(ident(x) for x in ctx['scope'].values()) and ident(ctx['owner']) and ident(ctx['computer']) and hex64(ctx['profile']))
    need(keys(g,'format scope grant_id session message issued expires active source_sha256 log_sha256 image') and g['format']=='de-normalized-image-read/1' and g['active'] is True and all(type(x) is int for x in (g['issued'],now,g['expires'])) and g['issued']<=now<g['expires']<=g['issued']+300 and ident(g['grant_id']) and hex64(g['source_sha256']) and hex64(g['log_sha256']) and re.fullmatch('de-[a-f0-9]{24}',g['session']) and ident(g['message']));ref_ok(g['image'])
    need(keys(a,'format representation profile scope intent_sha256 receipt_sha256 im grant_sha256 source_sha256 image session message log_sha256') and a['format']=='de-member-normalized-image/1' and a['representation']==req['representation'] and a['scope']==ctx['scope']==g['scope'] and a['profile']==ctx['profile'] and hex64(a['intent_sha256']) and a['receipt_sha256']==sha(canon(dict(intent_sha256=a['intent_sha256'],source_sha256=g['source_sha256'],image=g['image']))) and a['grant_sha256']==sha(canon(g)))
    need(all(canon(a[k])==canon(g[k]) for k in ('session','message','source_sha256','log_sha256','image')) and req['attachmentId']==g['image']['attachmentId']);b=a['im'];s=ctx['scope'];need(keys(b,'room origin reply sequence owner employee computer workspace question_sha256 answer_sha256') and b['room']==req['room']==s['room'] and b['origin']==req['origin'] and ident(b['reply']) and b['reply']!=b['origin'] and type(b['sequence']) is int and b['sequence']>0 and b['owner']==ctx['owner'] and b['employee']==s['employee'] and b['computer']==ctx['computer'] and b['workspace']==s['workspace'] and hex64(b['question_sha256']) and hex64(b['answer_sha256']))


def bind_confirmed(intent,receipt,im,g,log,now):
    """Trusted issuer only. receipt comes directly from the supervised saveImage operation."""
    try:
        need(keys(intent,'format representation scope profile owner computer origin question_sha256 session source_sha256') and intent['format']=='de-member-image-intent/1' and intent['representation']=='normalized');ctx={k:intent[k] for k in ('scope','profile','owner','computer')};ip=sha(canon(intent));need(canon(receipt)==canon(dict(intent_sha256=ip,source_sha256=g['source_sha256'],image=g['image'])) and intent['source_sha256']==g['source_sha256'] and intent['origin']==im['origin'] and intent['session']==g['session'] and intent['question_sha256']==im['question_sha256']);need(type(log) is bytes and 0<len(log)<=MAX_FILE and log.endswith(b'\n') and sha(log)==g['log_sha256']);lines=log.split(b'\n')[:-1];need(0<len(lines)<=512 and all(0<len(x)<=262144 for x in lines));h,*rows=[json.loads(x.decode(),object_pairs_hook=unique) for x in lines];need(h['type']=='session' and h['version']==4 and h['id']==g['session'] and h['cwd']=='/work' and h['isSeeded'] is False and h.get('delegationDepth')==0 and not h.get('origin') and not h.get('parentSession'));trace=[]
        for e in rows:
            k,d=e['type'],e['data'];need(not k.startswith(('tool/','tool-call/','subagent/','job/')))
            if k=='turn/start':need(d['turn']==1);trace.append('start')
            if k=='user/message' and d['source']['kind']=='user':
                b=d['content'];need(d['id']==g['message'] and d['role']=='user' and len(b)==2 and keys(b[0],'type text') and b[0]['type']=='text' and sha(b[0]['text'].encode())==im['question_sha256'] and canon(b[1])==canon(dict(type='image',attachment=g['image'])));trace.append('question')
            if k=='assistant/message':
                m=d['message'];b=m['content'];need(d['turn']==1 and m['role']=='assistant' and len(b)==1 and keys(b[0],'type text') and b[0]['type']=='text' and sha(b[0]['text'].encode())==im['answer_sha256']);trace.append('answer')
            if k=='turn/end':need(d['turn']==1 and d['reason']['kind']=='completed');trace.append('end')
        need(trace==['start','question','answer','end']);a=dict(format='de-member-normalized-image/1',representation='normalized',scope=ctx['scope'],profile=ctx['profile'],intent_sha256=ip,receipt_sha256=sha(canon(receipt)),im=im,grant_sha256=sha(canon(g)),**{k:g[k] for k in ('source_sha256','image','session','message','log_sha256')});validate(dict(room=im['room'],origin=im['origin'],attachmentId=g['image']['attachmentId'],representation='normalized'),ctx,a,g,now);return json.loads(canon(a))
    except Exception:raise Unavailable() from None


def release(req,authority,observe,opener,clock):
    try:
        ctx,a,g=authority();validate(req,ctx,a,g,clock());stamp=canon([ctx,a,g]);basis=canon(a['im']);need(canon(observe(req['origin']))==basis)
        buf=opener(a);need(type(buf) is bytes and len(buf)==g['image']['bytes'] and 'sha256:'+sha(buf)==req['attachmentId']);need(canon(observe(req['origin']))==basis);ctx,a,g=authority();validate(req,ctx,a,g,clock());need(canon([ctx,a,g])==stamp);return buf
    except Exception:raise Unavailable() from None

def main():
    import tenant_worker
    need(sys.platform=='linux' and os.getuid()==os.geteuid()!=0 and len(sys.argv)==1)
    for n in ('/seat','/svc','/copy','/node'):
        p=Path(n);need(p.resolve(strict=True)==p and os.statvfs(p).f_flag&os.ST_RDONLY)
    seat=Path('/seat');need(seat.stat().st_uid==0 and not seat.stat().st_mode&0o022);reg=admin_json(seat/'registration.json');need(keys(reg,'target revision public digest computer room im_base'));target=reg['target'];need(keys(target,'tenant workspace employee instance host') and all(ident(v) for v in target.values()));scope={k:target[k] for k in ('tenant','workspace','employee','instance')}|dict(room=reg['room']);need(admin_json(seat/'binding.json')==scope);url=re.fullmatch(r'http://127\.0\.0\.1:([1-9][0-9]{0,4})',reg['im_base']);need(url and int(url[1])<=65535)
    buf=sys.stdin.buffer.read(4097);need(0<len(buf)<=4096);request=json.loads(buf.decode(),object_pairs_hook=unique);need(keys(request,'room origin attachmentId representation member_session'));token=request.pop('member_session');need(type(token) is str and re.fullmatch('[A-Za-z0-9._~-]{20,2048}',token))
    def authority():
        need(admin_json(seat/'registration.json')==reg and admin_json(seat/'binding.json')==scope);owner=tenant_worker.active_profile(reg)['owner'];return dict(scope=scope,profile=reg['digest'],computer=reg['computer'],owner=owner),admin_json(seat/'image-association.json'),admin_json(seat/'image-grant.json')
    def observe(origin):
        with closing(http.client.HTTPConnection('127.0.0.1',int(url[1]),timeout=4)) as c:
            c.request('GET','/api/de-retained-dm/'+reg['room']+'/'+origin,headers={'Authorization':'Bearer '+token,'X-Company-Id':target['workspace'],'Cache-Control':'no-store'})
            with c.getresponse() as r:
                need(r.status==200 and r.getheader('Content-Type','').split(';')[0]=='application/json');raw=r.read(2049);need(len(raw)<=2048);return json.loads(raw.decode(),object_pairs_hook=unique)
    def read_file(a):
        # Trusted fixed helper, no member frame or credentials in child argv, stdin or env.
        z=subprocess.run(['/node','/svc/member-image-bytes.mjs'],stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,env={'PATH':'/usr/bin:/bin','HOME':'/nonexistent','LANG':'C.UTF-8'},cwd='/',timeout=10);need(z.returncode==0 and len(z.stdout)<=MAX_FILE);return z.stdout
    return release(request,authority,observe,read_file,lambda:int(time.time()))
if __name__=='__main__':
    try:data=main()
    except Exception:sys.exit(2)
    sys.stdout.buffer.write(data)