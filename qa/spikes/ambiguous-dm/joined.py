"""One isolated Cumora -> product resolver -> selected DSH runtime -> original private discussion."""
import json,sys,runpy,re
from pathlib import Path
H=Path(__file__).resolve().parent;sys.path.insert(0,str(H))
from binding import bind,need,h

def trimmed(x):
 if isinstance(x,list):return [trimmed(t) for t in x]
 if isinstance(x,dict):
  d={k:trimmed(v) for k,v in x.items() if k not in ('text','body')}
  for k in ('text','body'):
   if k in x and isinstance(x[k],str):d[k+'Sha256']=h(x[k]);
  return d
 return x

def exercise(im,call,report):
 report['at']='ambiguous';mid=im.ambiguous();need(mid['decision']=='clarify' and mid['sqlVerified'] is True,'NO_MIDPOINT');report['mid']=trimmed(mid);report['toolTurnsAtMidpoint']=len(report['turns']);report['at']='confirmed';chosen=im.confirm();b=bind(mid,chosen);report['resume']=trimmed(chosen);report['at']='selected_tool';answer,proof=call(b);report['turns'].append(proof);report['at']='readback';final=im.finish(chosen,answer);need(final.get('sqlVerified') is True and final.get('viewsVerified') is True,'NO_FINAL_READBACK');report['final']=trimmed(final);report['at']='done';report['outcome']='PASS';return report

def main():
 i=int(sys.argv[1]);p=Path(sys.argv[2]).resolve();need(i in (0,1) and p.parent.parent==(H.parents[1]/'evidence').resolve() and p.parent.name.startswith('t04-ambiguous-') and re.fullmatch(r'joined-[a-z0-9_-]+\.json',p.name),'BAD_PATH');p.parent.mkdir(exist_ok=True);report={'scope':'same run synthetic DMs, real native read, scripted model','outcome':'BLOCKED','at':'bootstrap','caseIndex':i,'turns':[],'remoteModelAttempts':0};
 with p.open('x',encoding='utf8') as out:
  try:
   from selected_turn import one
   chat=runpy.run_path(str(H/'im/driver.py'))['chat'];
   with chat(i) as im:exercise(im,one,report)
  except Exception as ex:
   s=str(ex);report['error']=s if re.fullmatch('[@a-zA-Z_0-9-]{1,75}',s) else type(ex).__name__
  out.write(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
 print(json.dumps({k:report.get(k) for k in ('outcome','at','caseIndex','error','toolTurnsAtMidpoint','remoteModelAttempts')}));return int(report['outcome']!='PASS')
if __name__=='__main__':sys.exit(main())
