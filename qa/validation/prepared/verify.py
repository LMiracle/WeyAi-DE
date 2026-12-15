import json,sys
from pathlib import Path
R=Path(__file__).resolve().parents[3]
def check(r):
    assert r['exit']==0 and '@isolated' in r['markers']
    p,k,end,obs=r['events'];assert [v['event'] for v in (p,k,end,obs)]==['prepared','crashed','restored','independent']
    assert k['exit'] is None and k['signal']=='SIGKILL' and k['states']==p['states'] and k['views']==p['views']
    assert p['pid']!=end['pid'] and end['rc']==0 and end['formerMemberHistoryStatus'] in (401,403,404) and end['removed']==200
    assert obs['pg']['runs']==obs['pg']['model']==0 and obs['pg']['departed'] and 'A-manager' not in obs['pg']['active'] and 'A-requester' in obs['pg']['active']
    assert len(obs['pg']['rows'])==3 and len(p['states'])==len(end['states'])==len(p['handles'])==2 and end['states']==obs['states']
    assert len({h['room'] for h in p['handles']})==len({h['id'] for h in p['handles']})==2
    truth=json.loads((R/'qa/fixtures/sales-week/expected.json').read_bytes());results=[]
    for i,(user,view) in enumerate([('A-requester','total'),('A-manager','byRegion')]):
        h=p['handles'][i];id,room=h['id'],h['room'];key=['A','A-sales',room,id,user];pre,=[s for s in p['states'] if s['key']==key];fin,=[s for s in end['states'] if s['key']==key];assert pre['state']=='prepared' and pre['reply_id'] is None and json.loads(pre['draft'])==truth[view]
        original,=p['views'][i];assert (original['author'],original['id'],original['room'],original['quote'])==(user,id,room,None)
        rows=[x for x in obs['pg']['rows'] if x['room']==room];assert rows[0]==original
        ops=[x for x in obs['ops'] if x['id']==id];old=[x for x in ops if x['pid']==p['pid']];new=[x for x in ops if x['pid']==end['pid']];assert len(old)+len(new)==len(ops)
        assert [x['op'] for x in old]==['audience','produce','decision','data-open','data-read','data-open','data-read','complete','audience'];assert [x['file'] for x in old if x['op']=='data-read']==['sales.csv','refunds.csv'];assert all(x['ok'] and x['listed'] and x['active'] for x in old if x['op']=='audience')
        dec=end['results'][i];assert dec['id']==id
        if i==0:
            assert [x['op'] for x in new]==['audience','audience','audience','post','audience'] and all(x['ok'] for x in new if x['op']=='audience');reply=rows[1];assert rows==end['views'][0] and len(rows)==2 and reply==dict(id=fin['reply_id'],room=room,author='A-sales',body=pre['draft'],quote=id);assert dec==dict(id=id,state='sent',replyId=reply['id']) and fin['state']=='sent' and fin['draft'] is None
        else:
            assert [x['op'] for x in new]==['audience','audience'] and all(x['listed'] and not x['active'] and not x['ok'] for x in new);assert rows==[original] and fin==pre and dec==dict(id=id,state='denied')
        results.append(dict(recipient=user,preCrashTool=sum(x['op']=='produce' for x in old),postRestartTool=sum(x['op']=='produce' for x in new),postRestartSend=sum(x['op']=='post' for x in new),storedReplies=len(rows)-1,state=dec['state']))
    return results
if __name__=='__main__':
    assert __debug__;print(json.dumps(check(json.loads(Path(sys.argv[1]).read_bytes())),ensure_ascii=False))
