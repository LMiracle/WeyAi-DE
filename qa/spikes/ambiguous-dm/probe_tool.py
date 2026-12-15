"""Isolated DSH preflight only, no IM. Use unique output path; preserve distinction in the receipt."""
import json,sys
from pathlib import Path
H=Path(__file__).resolve().parent;sys.path.insert(0,str(H));from binding import bind
from selected_turn import one

def run(i):
 rows=[{'org_id':'A','employee':'A-sales','conversation':'synthetic-origin-'+str(j),'message_id':'synthetic-src-'+str(j),'author':a,'text':t} for j,(a,t) in enumerate([('A-requester','请汇总本周销售额、退款额和净额。'),('A-peer','请按区域汇总本周销售，包括退款和净额。')])];qs=['synthetic-q-0','synthetic-q-1'];mid={'decision':'clarify','sqlVerified':True,'origins':rows,'questions':qs,'managerDm':'synthetic-mgr','ambiguousId':'synthetic-amb','clarifyId':'synthetic-clarify'};r=rows[i];choice={'action':'resume','originDm':r['conversation'],'originId':r['message_id'],'requesterId':r['author'],'questionId':qs[i],'decisionId':'synthetic-choice'};out,proof=one(bind(mid,choice));truth=json.loads((H.parents[1]/'fixtures/sales-week/expected.json').read_bytes()); assert proof['nativeValue']==truth[['total','byRegion'][i]];print(json.dumps({'scope':'DSH preflight; simulated envelopes; no Cumora or SQL', 'answer':out,'proof':proof},ensure_ascii=True))
if __name__=='__main__':run(int(sys.argv[1]))
