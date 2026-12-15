"""Run ONE joined offline-model integration. Takes an explicitly new evidence file, never reads .env."""
import json,re,runpy,sys
from pathlib import Path
H=Path(__file__).resolve().parent;sys.path.insert(0,str(H));W=H.parent/'weekly-dm'
from contract import Bound,public_event,digest,need,prior,ASK,privacy
from runtime import host,PERSONA,Session,local_peer
chat=runpy.run_path(str(W/'im/driver.py'))['chat']

def execute(report):
 with chat() as im:
  origin=im.start();bound=Bound(origin);sid=bound.sid;report['sid']=sid;report['origin']=public_event(origin)
  with host(PERSONA,sid) as holder,local_peer() as model:
   # Dataset entitlement is provisioned by host() before the conversation; a business decision never grants or upgrades it.
   rt=Session(holder,sid,model);report.update(runtime=rt.runtime,product=rt.hashes,container=rt.container,turns=rt.turns,deploymentGrant={'revision':1,'enabled':True,'when':'before_prompt','source':'test_deployment'},managerChangesEntitlement=False);report['at']='ask'
   q=rt.turn(origin['text'],origin['message_id'],'ask',[]);m=im.ask(origin,q);summary=bound.confirm(m);report.update(manager=public_event(m),question=m['question_id'],managerQuote=m['reply_to']);need(q==ASK and not rt.e.audits,'UNAPPROVED_READ');report['at']='approved'
   report['basisAcceptedFrom']=m['message_id'];total=rt.turn(summary,m['message_id'],'total',bound.hidden());val=rt.turns[-1]['result'];prior['check_answer'](total,{'stage':'total',**val});f=im.total(origin,total);prompt=bound.follow(f);report['follow']=public_event(f);report['at']='region'
   region=rt.turn(prompt,f['message_id'],'region',bound.hidden());prior['check_answer'](region,{'stage':'region','byRegion':rt.turns[-1]['result']});report['at']='im_readback';improof=im.regions(f,region);raw=improof['views']['manager']['rows'][1];need(raw['text']==m['text'] and raw['id']==m['message_id'],'MANAGER_SQL');del raw['text'];improof['privateManagerRowChecked']=True;privacy(improof['views']['requester'],bound.hidden());report['im']=improof
   rt.e.request('shutdown',{});need(rt.e.proc.wait(timeout=15)==0,'SDK_SHUTDOWN');report.update(at='finished',outcome='PASS',localResponses=sum(len(t['wires']) for t in rt.turns))

def main(dest):
 root=H.parents[1]/'evidence';p=Path(dest).resolve();need(p.parent.parent==root.resolve() and p.parent.name.startswith('t04-native-im-') and re.fullmatch(r'attempt-\d+\.json',p.name),'BAD_RECEIPT_PATH');p.parent.mkdir(exist_ok=True);r={'mode':'local-scripted-model','remoteModelAttempts':0,'externalCredentialsLoaded':False,'outcome':'BLOCKED','at':'startup'}
 with p.open('x',encoding='utf8') as f:
  try:execute(r)
  except Exception as exc:
   label=str(exc);r['error']=label if re.fullmatch(r'[@A-Za-z][A-Za-z_0-9-]{0,80}',label) else type(exc).__name__
  f.write(json.dumps(r,indent=2,ensure_ascii=False)+'\n')
 print(json.dumps({k:r.get(k) for k in ('outcome','at','localResponses','remoteModelAttempts','error')},ensure_ascii=True));return 0 if r['outcome']=='PASS' else 1
if __name__=='__main__':sys.exit(main(sys.argv[1]))
