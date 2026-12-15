"""T04 combined QA driver. Only --live sends the three synthetic turns to the configured model."""
import json,re,runpy,sys
from pathlib import Path
H=Path(__file__).resolve().parent

class RunFailed(Exception):pass

def weekly(im,engine):
 p=runpy.run_path(str(H/'policy.py')); read=runpy.run_path(str(H/'tool_host.py'))['read'];safe=p['check_answer'];need=p['need'];origin=im.start();discussion=p['Discussion'](origin,read);anchors=[]
 def record(role,m):anchors.append(dict(kind=role,**{k:m[k] for k in ('org_id','employee','author','conversation','message_id')}))
 record('origin',origin)
 with engine() as e:
  try:
   facts={'stage':'clarify'};question=safe(e.turn(discussion.sid,origin['text'],facts),facts);manager=im.ask(origin,question);decision=discussion.confirm(manager);record('decision',manager)
   totalFacts=discussion.facts(origin,'total');totalText=safe(e.turn(discussion.sid,decision,totalFacts),totalFacts);follow=im.total(origin,totalText);regionFacts=discussion.facts(follow,'region');record('follow',follow)
   regionText=safe(e.turn(discussion.sid,follow['text'],regionFacts),regionFacts);views=im.regions(follow,regionText);need(views.get('sqlVerified') is True and views.get('viewsVerified') is True,'NO_DURABLE_VIEW');ep=e.proof()
  except Exception as cause:
   diag=e.proof(); label=str(cause);label=label if re.fullmatch(r'[@A-Za-z0-9_:-]{1,120}',label) else type(cause).__name__
   raise RunFailed({'failure':label,'engine':diag,'anchors':anchors,'reads':discussion.audits}) from None
 mgr_rows=views['views']['manager']['rows'];assert len(mgr_rows)==2 and 'SYNTH-A-MANAGER-ONLY' in mgr_rows[1]['text'];views['privateConfirmationMatched']=True;mgr_rows[1].pop('text') # never copy the private confirmation into the persisted combined evidence
 return {'scope':'T04 synthetic weekly DM, real IM/DSH, host-mediated table tool; model mode in engine record','session':discussion.sid,'inputs':anchors,'question':manager['question_id'],'managerQuote':manager['reply_to'],'answers':{'clarify':question,'total':totalText,'region':regionText},'facts':[totalFacts,regionFacts],'reads':discussion.audits,'engine':ep,'im':views}

if __name__=='__main__':
 if sys.argv[1:] not in (['--live'],['--offline']):raise SystemExit('--offline or explicit --live required')
 try:
  chat=runpy.run_path(str(H/'im/driver.py'))['chat'];engine=runpy.run_path(str(H/'engine/engine.py'))['engine'];
  with chat() as im:out=weekly(im,lambda:engine(mode=sys.argv[1][2:]))
  print(json.dumps(out,ensure_ascii=True))
 except RunFailed as failure:
  print(json.dumps(failure.args[0],ensure_ascii=True));sys.exit(1)
 except Exception as e:
  safe=str(e);print(json.dumps({'failure':safe if type(e) is ValueError and re.fullmatch(r'[A-Za-z0-9:_=-]{1,180}',safe) else type(e).__name__}));sys.exit(1)
