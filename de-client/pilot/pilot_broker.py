"""Pilot-only adapter for the signed, single-worker lifecycle broker."""
import hashlib, json, os, time
from pathlib import Path

class Stopped:
    # Only minted after OwnedWorker.stop has observed the owned namespace exit.
    def __init__(self,proc):
        self.proc=proc
    def stop(self):
        return self.proc.returncode is not None
    def close(self):pass


def managed(parent):
    class Managed(parent):
        generation=0
        pending=None
        paused=False
        def accept(self,req):
            if not isinstance(req,dict) or req.get('phase') not in ('stop','start'):
                return super().accept(req)
            from tenant_retire import OwnedWorker
            def require(ok):
                if not ok:raise ValueError('ACTIVATION_RECONCILE')
            def encode(x):return json.dumps(x,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()
            require(set(req)=={'phase','ticket','signature'})
            t=req['ticket'];phase=req['phase']
            require(type(t) is dict and set(t)==set(self.binding)|{'format','action','generation','request_id','expires','version','next','worker','anchor'})
            self.public.verify(bytes.fromhex(req['signature']),encode(t))
            require(all(encode(t[k])==encode(v) for k,v in self.binding.items()) and t['format']=='de-pilot-maintain/1')
            action=t['action'];rid=t['request_id'];g=t['generation']
            require(type(g) is int and g==self.generation and len(rid)==32 and bytes.fromhex(rid).hex()==rid)
            require((t['version'],t['next']) in (('1.0.0','1.0.1'),('1.0.1','1.0.0')) if action in ('upgrade','rollback') else t['version']==t['next'] and action in ('pause','resume'))
            with self.guard,self._lock('.lifecycle-lock','ACTIVATION_RECONCILE'):
                require(not any(os.path.lexists(p) for p in (self.fence,self.proof,self.receiver_fence)))
                require(type(t['expires']) is int and time.time()<t['expires']<=time.time()+90)
                v=t['version'] if phase=='stop' else t['next']
                require(v in ('1.0.0','1.0.1') and (self.state_directory/'program').read_text()==v)
                if phase=='stop':
                    require(not self.paused and self.pending is None and action in ('pause','upgrade','rollback'))
                    require(self.worker is not None and self.worker.stop())
                    self.worker=Stopped(self.proc);self.paused=True
                    if action!='pause':self.pending=encode(t)
                else:
                    require(self.paused and self.worker.stop() and action!='pause')
                    require((action=='resume' and self.pending is None) or self.pending==encode(t))
                    code=Path('/opt/weyai-de/pilot-programs')/v/'tenant_worker.py'
                    require(hashlib.sha256(code.read_bytes()).hexdigest()==t['worker'])
                    self.worker=None;self.proc=self.launch()
                    self.worker=OwnedWorker(self.proc,self.uid,self.launch_namespace,expected_argv=self.worker_argv)
                    self.paused=False;self.pending=None
                if self.pending is None:self.generation+=1
                return dict(phase=phase,request_id=rid,generation=self.generation)
    return Managed
