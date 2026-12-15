"""Read back a completed run without any network, database, model or secrets."""
import argparse,collections,hashlib,json,re,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3];pars=argparse.ArgumentParser();pars.add_argument('run_id');pars.add_argument('--archive',action='store_true');args=pars.parse_args();assert re.fullmatch('verify13-group-[0-9a-f]{16}',args.run_id)
D=ROOT/'qa/evidence'/args.run_id;raw=(D/'run.json').read_bytes();r=json.loads(raw);sha=lambda b:hashlib.sha256(b).hexdigest();assert r['runId']==D.name and r['outcome']=='PASS_FIXTURE' and r['imExit']==r['remoteAttempts']==0 and r['dshCleanExitCount']==3 and r['projectContainersRemaining'] is False
for path,digest in r['sources'].items():assert (path.startswith('de-client/group/') or path.startswith('qa/validation/groups/')) and sha((ROOT/path).read_bytes())==digest,path
E=r['events'];select=lambda tag:[v for v in E if v['tag']==tag];cases=select('case');turns=r['turns'];I=r['instances'];assert len({i['session'] for i in I})==len({i['container'] for i in I})==3
actual={};receipts=set();callids=set()
for t in turns:
    assert len([i for i in I if i['binding']['employee_id']==t['employee'] and i['session']==t['session'] and i['conversation']==t['room']])==1
    cs=t['toolCalls'];aud=t['audit'];assert len(cs)<=1 and ((not cs and not aud) or [v['type'] for v in aud]==['decision','data-open','data-read','data-open','data-read','complete'])
    if cs:
        cid=cs[0]['callId'];assert cs[0]['name']=='read_weekly_sales' and cid not in callids and all(v['callId']==cid and v['sessionId']==t['session'] for v in aud);callids.add(cid)
    k=(t['root'],t['employee']);actual[k]=t
expected={'dm':(0,0,1),'vocative':(0,1,1),'mention':(0,1,1),'humanOnly':(0,0,0),'statement':(0,0,0),'split':(1,1,2),'echo':(0,0,0),'chatter':(0,0,0),'sameRole':(0,0,1),'unclear':(0,0,1),'barrier':(1,0,0),'dmAfterCorrection':(0,0,1),'draftRevoke':(1,0,0)};assert [c['case'] for c in cases]==list(expected);total=collections.Counter();summ=[];sql,=select('sql');db={x['id']:x for x in sql['rows']}
for c in cases:
    name=c['case'];rows=[t for t in turns if t['case']==name or name=='split' and t['case']=='splitReview'];cnt=collections.Counter();
    for t in rows:assert t['root']==c['root'];cnt[t['employee']]+=len(t['toolCalls'])
    s,f,posted=expected[name];assert (cnt['A-sales'],cnt['A-finance'],len(c['replies']))==(s,f,posted);total.update(cnt);assert all(total[k]==v for k,v in c['cumulativeToolCalls'].items())
    for msg in c['replies']:
        assert msg['id'] not in receipts and msg['quote']==c['root'];receipts.add(msg['id']);action=dict(c['actions'])[msg['author']];assert (action=='work' and actual[c['root'],msg['author']]['answerHash']==msg['bodyHash']) or (action=='clarify' and not rows)
        if c['conversation']==select('visibility')[0]['group']:assert db[msg['id']]['quote']==c['root'] and db[msg['id']]['author']==msg['author']
    summ.append({'case':name,'toolCalls':{'A-sales':s,'A-finance':f},'visibleReplies':posted,'scriptedModelCalls':sum(t['scriptedModelCalls'] for t in rows)})
bar,=select('barrier');held={h['case']:h for h in select('held')};vis,=select('visibility');hold,=select('nativeHold');assert hold['cliExit']!=0 and hold['root']==next(c['root'] for c in cases if c['case']=='split');assert bar['outcome']=='yield' and bar['root']!=bar['otherRoot'] and db[bar['correction']]['quote']==bar['otherRoot'] and int(bar['before']['cursor'])<db[bar['correction']]['seq']<=int(bar['after']['cursor']);assert bar['draftHash']==held['barrier']['draftHash']==actual[bar['root'],'A-sales']['answerHash'];assert vis['employeePost']['discarded']==held['draftRevoke']['draftHash']==actual[vis['revDraft'],'A-sales']['answerHash'];assert not [x for x in db.values() if x['quote'] in (bar['root'],vis['revDraft']) and x['author']=='A-sales'];assert sql['staleDraftRows']==0 and sql['remaining']==['A-finance','A-requester'] and vis['employeePost']['context']==403 and vis['peerPost']['history']==404 and vis['group']!=vis['otherGroup'];assert all(vis[role]['wsSensitive'] is False and vis[role]['sidebarGroup'] is False for role in ['peerPost','otherTenant'])
assert not any(x['author']=='A-sales' and x['seq']>=db[bar['root']]['seq'] for x in db.values()), 'unexpected sales write, quoted or not, after the first held root'
obs={'integration':'PASS_FIXTURE','releaseGate':'NOT_RUN','runId':r['runId'],'upstream':r['cumora'],'sourceReceipt':'run.json','sha256':sha(raw),'actualToolCalls':dict(total),'scriptedModelCalls':sum(t['scriptedModelCalls'] for t in turns),'sdkTurns':len(turns),'groupSqlMessages':len(db),'groupSqlQuotedEmployeeReplies':len(sql['groupReplyIds']),'staleDraftRows':sql['staleDraftRows'],'sourceModes':{v['case']:dict(v['sources']) for v in select('input')},'scenarios':summ}
if args.archive:
    with (D/'cases.json').open('x',encoding='utf8') as f:json.dump(obs,f,ensure_ascii=False,indent=2);f.write('\n')
print(json.dumps({k:v for k,v in obs.items() if k not in ('sourceModes','scenarios')},ensure_ascii=True))
