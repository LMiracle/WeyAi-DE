"""Controller in PID 1 of the dedicated Cumora/DSH seat. Stdio RPC only."""
from contextlib import ExitStack, redirect_stdout
import hashlib,json,os,re,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from seat import QA,require,error_code
import delivery as d, live_release as lr
from live_relay import Mailbox,listener

OWNER='A-backup'

def main():
    import worker, publish, people
    emit=sys.stdout
    def event(obj):print('@demo '+json.dumps(obj,ensure_ascii=True,separators=(',',':')),file=emit,flush=True)
    with ExitStack() as stack,redirect_stdout(sys.stderr):
        scope=Path('/proc/self/cgroup').read_text().strip().removeprefix('0::');require(re.fullmatch(r'/system.slice/weyai-sales-demo-[0-9a-f]{16}\.scope',scope),'SCOPE')
        require(Path('/sys/fs/cgroup'+scope,'memory.swap.max').read_text().strip()=='0','SWAP');event({'event':'namespace','namespace':os.readlink('/proc/self/ns/mnt')})
        worker.preinstall();worker.verify_sandbox();publish.isolated();im=stack.enter_context(people.company())
        box=Mailbox();base=stack.enter_context(listener(box));native=None;started=False;review=None;snapshot=None
        event({'event':'ready','data':{'phase':'draft'}})
        while line:=sys.stdin.buffer.readline((4<<20)+1):
            if len(line)>(4<<20) or not line.endswith(b'\n'):break
            try:
                msg=json.loads(line);op=msg['op'];data=None
                if op=='review':
                    require(not started,'ALREADY_STARTED');b=d.review(OWNER,im)['release'];manifest=lr.inputs(b);review={'base':b,'live':d._sha(d._canon(manifest)),'manifest':manifest};data=review
                elif op=='deploy':
                    require(review and not started and msg=={'op':'deploy','base':review['base'],'live':review['live']},'APPROVAL_REQUIRED');started=True
                    b=review['base'];d.approve(OWNER,im,b);lr.approve(b,msg['live']);slot,release,facts=d.install(OWNER,im);require(b==release==facts['installed_digest'],'BASE_READBACK')
                    info=lr.install(slot,b);require(info['release']==review['live'],'LIVE_READBACK');sys.path.insert(0,str(info['layer']))
                    import live_worker
                    require(Path(live_worker.__file__).resolve()==info['layer']/'live_worker.py','LIVE_SOURCE');snapshot=stack.enter_context(live_worker.serve(im,OWNER,slot,b,base));data=snapshot()
                elif op=='native_web':
                    if native is None:
                        from live_web_inner import NativeWeb
                        native=NativeWeb(im)
                        if hasattr(native,'close'):stack.callback(native.close)
                    data=native.handle(msg)
                elif op=='model_take':data=box.take()
                elif op=='model_finish':data=box.finish(msg['id'],msg['result'])
                elif op=='audit':
                    require(snapshot is not None,'OFFLINE');rows=im.sql(im.rooms[OWNER]);require(rows==im.view(OWNER,im.rooms[OWNER]),'HISTORY_READBACK')
                    binding=im._query("SELECT json_build_object('device',c.id,'employee',p.id,'org',p.company_id,'heartbeat',c.last_seen_at IS NOT NULL) FROM participants p JOIN computers c ON c.id=p.computer_id AND c.company_id=p.company_id WHERE p.company_id='A' AND p.id='A-sales' AND c.revoked_at IS NULL")
                    data=dict(worker=snapshot(),binding=binding,rows=rows,live=review['live'],base=review['base'])
                elif op=='_stop':break
                else:raise ValueError('UNKNOWN_OPERATION')
                event({'ok':True,'data':data})
            except Exception as exc:event({'ok':False,'error':error_code(exc)})
if __name__=='__main__':
    try:main()
    except Exception as exc:print('@demo '+json.dumps({'event':'failed','error':error_code(exc)}),flush=True);sys.exit(2)
