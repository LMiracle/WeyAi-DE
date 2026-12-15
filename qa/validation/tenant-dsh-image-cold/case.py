from contextlib import contextmanager
from hashlib import sha256
from http.server import HTTPServer,BaseHTTPRequestHandler
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from PIL import Image
import base64,io,json,os,re,shutil,struct,subprocess as sp,sys,time,traceback,zlib
HERE=Path(__file__).resolve().parent;QA=HERE.parent;ROOT=HERE.parents[2];sys.path.insert(0,str(QA/'tenant-runtime'));import scenario as rt
w=rt.w;need=rt.need;enc=rt.encode;H=lambda b:sha256(b).hexdigest();emit=lambda k,v:rt.emit('observation',{k:v})

def raster(nonce):
    def chunk(tag,data):return struct.pack('>I',len(data))+tag+data+struct.pack('>I',zlib.crc32(tag+data))
    # Distinctive red and blue halves; nonce-bearing ancillary metadata belongs only to input.
    row=bytes([0])+bytes([220,32,32])*16+bytes([32,32,220])*16
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',32,16,8,2,0,0,0))+chunk(b'tEXt',b'Description\0'+nonce.encode())+chunk(b'IDAT',zlib.compress(row*16))+chunk(b'IEND',b'')

def decoded(data):
    with Image.open(io.BytesIO(data)) as img:
        fmt=img.format;w,h=img.size;rgb=img.convert('RGB');a=rgb.getpixel((w//4,h//2));b=rgb.getpixel((3*w//4,h//2));need(a[0]>a[2]+100 and b[2]>b[0]+100,'COLOR_REGIONS');return dict(format=fmt,width=w,height=h,left=a,right=b,sha256=H(data),bytes=len(data))

@contextmanager
def model(calls):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*a):pass
        def do_POST(self):
            calls.append('attempt');
            try:
                size=int(self.headers['Content-Length']);need(0<size<=131072 and len(calls)==1 and self.path=='/v1/chat/completions','WIRE');d=json.loads(self.rfile.read(size));blocks=[b for msg in d['messages'] if msg['role']=='user' and isinstance(msg['content'],list) for b in msg['content']];image,=[b['image_url']['url'] for b in blocks if b['type']=='image_url'];mime,blob=image.split(';base64,');need(mime in ('data:image/jpeg','data:image/webp','data:image/png') and d['stream'] and any(b.get('text')=='Describe test pixels.' for b in blocks),'IMAGE_WIRE');calls[0]=decoded(base64.b64decode(blob,validate=True))|dict(media_type=mime[5:]);body=b''.join(b'data: '+enc(dict(id='qa-image',model='file-read-pilot',object='chat.completion.chunk',choices=[dict(index=0,delta=delta,finish_reason=fr)]))+b'\n\n' for delta,fr in ((dict(role='assistant',content='IMAGE_OK'),None),({},'stop')))+b'data: [DONE]\n\n';self.send_response(200);self.send_header('Content-Type','text/event-stream');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
            except Exception:self.send_error(400)
    with HTTPServer(('127.0.0.1',0),Handler) as h:
        t=Thread(target=h.serve_forever,daemon=True);t.start()
        try:yield h.server_port
        finally:h.shutdown();t.join(4);need(not t.is_alive(),'STOP')

def main(mode,nonce):
    need(mode=='accept' and re.fullmatch('[a-f0-9]{16}',nonce) and os.getpid()==1 and Path('/proc/self/cgroup').read_text().strip()=='0::/system.slice/weyai-tenant-runtime-'+nonce+'.scope','SCOPE');print('@namespace '+os.readlink('/proc/self/ns/mnt'),flush=True);rt.mark('input_and_runtime');scope=dict(tenant='de-demo-org',workspace='A',employee='A-sales',instance='img-'+nonce,room='dm-'+nonce);sid='de-'+H(enc(scope))[:24];raw=raster(nonce);inp=decoded(raw);emit('source',inp);calls=[]
    try:
        with TemporaryDirectory(dir='/tmp',prefix='cold-image-') as temp:
            root=Path(temp);active=root/'active';svc=root/'svc';trust=root/'seat';copy=root/'copy';src=root/'original.png';src.write_bytes(raw);src.chmod(0o444);rt.materialize_runtime(active)
            for f in (svc,trust,copy):f.mkdir();f.chmod(0o755)
            for f in [ROOT/'de-client/employee/engine.py',ROOT/'de-client/conversation/dsh-image-read.mjs',HERE/'image-probe.mjs',HERE/'runtime.py']:
                shutil.copyfile(f,svc/f.name);(svc/f.name).chmod(0o444)
            def savecfg(name,value):
                p=trust/name;t=p.with_suffix('.new');t.write_bytes(enc(value));t.chmod(0o444);t.replace(p)
            savecfg('scope.json',scope)
            def start(op,label,mp,mounts):
                f=root/(label+'.mode');f.write_text(op);f.chmod(0o444);home=root/label;home.mkdir(mode=0o700);os.chown(home,w.UID,rt.GID);args=w.kernel_root()+['--ro-bind',str(svc),'/svc','--bind',str(home),'/work','--ro-bind',str(active),'/image','--ro-bind',str(f),'/qa-mode',*mounts,'--',*w.DROP,'/usr/bin/python3','-IB','/svc/runtime.py'];p=sp.run(args,input=enc(dict(session=sid,port=mp)),env=w.ENV,capture_output=True,timeout=78,umask=0o022);v=json.loads(p.stdout);need(type(v) is dict,'FRAME');
                if p.returncode:emit('child_error',v);raise ValueError('FAILED_'+label.upper())
                return home,v
            with model(calls) as mp:
                rt.mark('native_normalize');home,r=start('seed','writer',mp,['--ro-bind',str(src),'/source.png']);emit('writer',r);need(r['out']['ok'],'IMAGE_CODEC');ref=r['out']['ref'];sha=ref['attachmentId'][7:];need(re.fullmatch('[a-f0-9]{64}',sha) and sha!=H(raw) and ref['width']==16 and ref['height']==8 and ref['originalDimensions']==dict(width=32,height=16) and ref['mediaType']=='image/jpeg','NORMALIZE');obj=Path('dsh/attachments/v1/objects')/sha[:2]/sha;log=Path('dsh/sessions/--work--')/sid/'session.v4.jsonl';data=(home/obj).read_bytes();norm=decoded(data);need(nonce.encode() not in data and H(data)==sha and len(data)==ref['bytes'] and norm['format']=='JPEG' and (norm['width'],norm['height'])==(16,8) and r['out']['path']=='/work/'+obj.as_posix(),'OBJECT');logdata=(home/log).read_bytes();rows=[json.loads(x) for x in logdata.splitlines()];u,=[e['data'] for e in rows if e['type']=='user/message' and e['data'].get('id')==r['message']];need(u['source']['kind']=='user' and [b for b in u['content'] if b['type']=='image']==[dict(type='image',attachment=ref)],'LOG_REF');need(len(calls)==1 and isinstance(calls[0],dict),'MODEL_IMAGE');emit('normalized',norm);emit('registered',dict(ref=ref,log=log.as_posix(),object=obj.as_posix(),source_sha256=H(raw),log_sha256=H(logdata),message=r['message'],session=sid,scope=scope,archive=rt.ARCHIVE_SHA));grant=dict(format='de-normalized-image-read/1',grant_id='grant-'+nonce,scope=scope,session=sid,message=r['message'],source_sha256=H(raw),log_sha256=H(logdata),image=ref,active=True,issued=int(time.time())-1,expires=int(time.time())+220);savecfg('grant.json',grant);rt.mark('independent_image_copy')
                for rel in (obj,log):p=copy/rel;p.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(home/rel,p);p.chmod(0o444)
                for p in copy.rglob('*'):
                    if p.is_dir():p.chmod(0o755)
                need(not (home/obj).samefile(copy/obj) and {p.relative_to(copy) for p in copy.rglob('*') if p.is_file()}=={obj,log},'COPY');results={}
                def read(label,allowed,attempted):
                    _,v=start('read',label,mp,['--ro-bind',str(trust),'/seat','--ro-bind',str(copy),'/copy']);out=v.pop('out');released=base64.b64decode(out['bytes'],validate=True) if out.get('ok') else b'';need(v['start']>r['exit_at'] and v['methods']==['initialize','shutdown'] and v['sdk_exit']==0 and out['attempted']==attempted,'COLD_SDK');need((out.get('ok') is True and released==data) if allowed else out==dict(ok=False,error='IMAGE_UNAVAILABLE',attempted=attempted),'RELEASE');results[label]=dict(allowed=allowed,released=len(released),sha256=H(released) if released else None,attempted=attempted,methods=v['methods'],start=v['start'],exit_at=v['exit_at']);emit('reads',results)
                read('granted',True,1);savecfg('grant.json',grant|dict(active=False));read('revoked',False,0);savecfg('grant.json',grant);(copy/obj).chmod(0o600);(copy/obj).write_bytes(bytes([data[0]^1])+data[1:]);(copy/obj).chmod(0o444);read('wrong_bytes',False,1);need((home/obj).read_bytes()==data and (home/log).read_bytes()==logdata and src.read_bytes()==raw and len(calls)==1,'UNCHANGED');emit('preserved',dict(source=H(raw),object=sha,log=H(logdata)))
        need(not root.exists(),'CLEANUP');rt.mark('private_state_removed');rt.emit('result',dict(status='PASS',cold_model_calls=0,cold_prompt_calls=0,allowed=1,denied=2,formal_release=False))
    finally:emit('model_wire',calls)
if __name__=='__main__':
    try:main(*sys.argv[1:])
    except Exception as e:rt.emit('error',dict(stage=rt.phase,code=rt.safe_code(e),sites=[f'{Path(x.filename).name}:{x.lineno}' for x in traceback.extract_tb(e.__traceback__)[-5:]]));sys.exit(2)
