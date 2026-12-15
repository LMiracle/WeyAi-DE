"""Transport for an explicitly registered *local disposable* container only. No remote contexts, arbitrary commands, shell, mounts or credentials in the deploy API."""
import json,re,subprocess as sp
from ledger import need,canon,Refused
DC=['docker','--context','desktop-linux'];PIPE='npipe:////./pipe/dockerDesktopLinuxEngine'

def docker(args,**kw):
    res=sp.run(DC+args,stdout=sp.PIPE,stderr=sp.PIPE,timeout=kw.pop('timeout',75),**kw)
    if res.returncode:
        try:code=json.loads(res.stdout)['error']
        except (ValueError,TypeError,KeyError):code=None
        if type(code) is str and re.fullmatch(r'(RUNTIME_(INSTALL|VERIFY)|VERSION|COMPANION)_(SIGNATURE|BINDING|PAYLOAD|INVALID_INPUT|PROCESS|ACTIVE_MEMBERS|ACTIVE_PAYLOAD|SIZE|HOST|CONFIG_APPROVAL|RUNTIME_PIN)|NOT_INSTALLED|SOURCE_DRIFT|INSTALLED_PAYLOAD|RECEIVER_ERROR|TARGET|ROOT|ARCHIVE|UPLOAD_DIGEST|BINDING',code):raise Refused('TARGET_'+code)
        raise Refused('LOCAL_ENGINE_REFUSED')
    return res.stdout
class LocalSeat:
    def __init__(self,cid,image,label,files):
        need(re.fullmatch('[0-9a-f]{64}',cid) and re.fullmatch('sha256:[0-9a-f]{64}',image) and re.fullmatch('de-pilot-[0-9a-f]{16}',label),'LOCAL_TARGET');self.cid,self.image,self.label,self.files=cid,image,label,files;self.trace=[]
    def identity(self):
        need(docker(['context','inspect','desktop-linux','--format','{{.Endpoints.docker.Host}}']).decode().strip()==PIPE,'LOCAL_ONLY');v=json.loads(docker(['inspect',self.cid]))[0];cfg=v['HostConfig'];need(v['Id']==self.cid and v['Image']==self.image and v['State']['Running'] and v['Config']['Labels'].get('de.release.test')==self.label and v['Config']['User']=='65534:65534' and cfg['NetworkMode']=='none' and cfg['ReadonlyRootfs'] and cfg['CapDrop']==['ALL'] and not cfg['Privileged'] and 'no-new-privileges' in cfg['SecurityOpt'],'LOCAL_TARGET');return 'docker-local:'+self.cid
    def _exec(self,verb,digest,**kw):
        need(verb in ('upload-runtime','upload-employee','apply','inspect') and re.fullmatch('[0-9a-f]{64}',digest),'ACTION');self.identity();self.trace.append(verb);return json.loads(docker(['exec','-i',self.cid,'/usr/bin/python3','-I','-B','/trusted/receiver.py',verb,digest],timeout=120,**kw))
    def install(self,b,d):
        need(self.identity()==b['binding'],'HOST_BINDING');
        for name,path in [('runtime',self.files.runtime),('employee',self.files.employee)]:
            with path.open('rb') as f:r=self._exec('upload-'+name,b[name+'_sha256'],stdin=f)
            need(r['bytes']==path.stat().st_size and r['sha256']==b[name+'_sha256'],'TRANSFER_RECEIPT')
        need(self._exec('apply',d,input=canon(b).encode())=={'applied':d},'APPLY_RECEIPT')
    def inspect_release(self,d):
        facts=self._exec('inspect',d,stdin=sp.DEVNULL);facts['binding']=self.identity();return facts
