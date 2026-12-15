"""D4: use the existing delivery, signer and activation endpoints. No chat dispatch here."""
import secrets, threading, time
from pathlib import Path
import team_bundle as bundle
from store import need
from runtime_gate import RuntimeGate
from tenant_delivery import WslTarget


def take_model(boxes):
    for employee, box in boxes.items():
        work = box.take()['work']
        if work is not None:
            return {'work':dict(work,employee=employee)}
    return {'work':None}


class Targets:
    def __init__(self,user,bases,peer,org,group):
        self.user,self.peer,self.org,self.group=user,peer,org,group
        self.seats={e:WslTarget(user,base=base) for e,base in bases.items()}
        self.bindings={}
        self.calls=[]

    def supports_group_profile(self,cfg,seen):
        emp=cfg['employee'];a=self.bindings.get(emp)
        return bool(a and cfg['tenant']==self.org and cfg['workspace']=='A' and
                    a['authorized']==seen and a['revision']==cfg['revision'] and
                    bundle.allowed(emp,cfg['profile'],self.group))

    def call(self,op,target,revision,digest,**fields):
        emp=target['employee'];a=self.bindings.get(emp)
        need(emp in self.seats and (target['tenant'],target['workspace'],target['host'])==
             (self.org,'A',bundle.HOSTS[emp]) and type(revision) is int and revision>0,409,'TARGET_MISMATCH')
        need((op=='authorize' and not a) or (op!='authorize' and a and
              (a['target'],a['revision'],a['authorized'])==(target,revision,digest)),409,'TARGET_MISMATCH')
        entry=dict(employee=emp,op=op,digest=digest);self.calls.append(entry)
        if op in ('activate','presence'):
            result=self.peer.request(dict(op=op,target=target,revision=revision,digest=digest,**fields))
        else:
            need(op in ('authorize','apply','inspect'),409,'TARGET_MISMATCH')
            if op=='apply':need(self.supports_group_profile(fields['body']['config'],digest),409,'TEAM_SCOPE')
            result=self.seats[emp].call(op,target,revision,digest,**fields)
        entry['ack']=True
        return result


class Trial:
    def __init__(self,d,setup,actor,web,other):
        self.d,self.setup,self.actor,self.web,self.other=d,setup,actor,web,other
        self.seats=d.target;self.lock=threading.Lock();self.pins={}

    def trial_asset(self,name,data):
        if name!='app.js':return data
        anchor=b"const unsupported=['groups','skills','plugins'].some(k=>current?.profile?.[k]?.length);"
        need(data.count(anchor)==1,500,'UI_CHANGED')
        return data.replace(anchor,b"const unsupported=current?.profile?.groups?.length!==1||['skills','plugins'].some(k=>current?.profile?.[k]?.length);")+b'\n;'+Path(__file__).with_name('trial.js').read_bytes()

    def available(self,actor,org,emp,v):
        return (actor==self.actor and org==self.seats.org and emp not in self.seats.bindings and
                bool(v.get('digest')) and bundle.allowed(emp,v['profile'],self.seats.group))

    def prepare(self,actor,org,emp,pin):
        with self.lock:
            v=self.d.store.detail(actor,org,emp)
            need(self.available(actor,org,emp,v) and pin==v['digest'],409,'TEAM_SCOPE')
            bundle.read(emp)
            a=self.d.authorize(actor,org,emp,pin)
            self.seats.bindings[emp]=a
            need(self.seats.peer.request(dict(op='bind',approval=a))=={'bound':True},409,'TARGET_AUTH_REQUIRED')
            device=self.setup['devices'][emp]
            RuntimeGate(self.d).prepare(actor,org,emp,pin,device['computer'],device['room'],self.web.origin+'/')
            self.pins[emp]=pin
            return dict(digest=pin,prepared=True)

    def _enter(self,member,org,emp,pin,url):
        need(org==self.seats.org and self.pins.get(emp)==pin and url==self.web.origin+'/',403,'FORBIDDEN')
        need(self.seats.peer.request(dict(op='online'))['ready'],409,'BOTH_EMPLOYEES_REQUIRED')
        with member.bootstrap_lock:
            token=secrets.token_urlsafe(32);member.ticket=(token,time.monotonic()+20)
            return member.origin+'/enter/'+token

    def member_entry(self,*args):return self._enter(self.web,*args)
    def peer_entry(self,*args):return self._enter(self.other,*args)
