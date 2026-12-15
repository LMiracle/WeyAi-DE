"""Verify the sanitized final receipt without touching Docker or a live service."""
import json
from pathlib import Path
import re
import sys


def verify(v):
    if v['status']!='PASS_DOCKER_EMPLOYEE_FLOW':
        raise SystemExit('NOT_FULL_PASS: '+v.get('error',v['status']))
    b=v['browser'][-1]
    assert b['event']=='result' and b['stage']=='done' and b['dialogs']==2 and b['denied']==0 and b['profile_removed']
    assert b['onboard']['http']==b['replaced']['http']==202 and [p.split('/')[-1] for p in b['posts']]==['session','A-sales','freeze','onboard','replace-container']
    assert len(b['quotes'])==len(b['member_writes'])==2
    before,after=v['initial_worker'],v['replacement_worker']
    assert all(re.fullmatch('[a-f0-9]{64}',w['id']) for w in (before,after)) and before['id']!=after['id']
    assert all(before[k]==after[k] for k in ('image','state_volume','network')) and v['old_container_removed']
    events=v['old_container_events']; assert [x[0] for x in events]==['stop','destroy'] and events[0][1]<events[1][1]
    first,next_=v['initial_heartbeat'],v['replacement_heartbeat']
    assert first['assignment']==next_['assignment'] and first['device']['id']==next_['device']['id']
    assert first['device']['last_heartbeat']<next_['device']['last_heartbeat'] and first['device']['daemon_version']==next_['device']['daemon_version']=='weyai-tenant/1'
    four=v['final']['postgres']; history=v['final']['history']; quotes=b['quotes']
    assert len(four)==len(history)==4 and len({x['id'] for x in four})==4 and len({x['room'] for x in four})==1
    for j,(q,m,r) in enumerate(zip(quotes,history[::2],history[1::2])):
        assert b['member_writes'][j]==q['question']==m['body'] and q['answer']==r['body']
        assert [(m['id'],m['author'],m['quote']),(r['id'],r['author'],r['quote'])]==[(q['id'],'A-backup',None),(q['reply'],'A-sales',q['id'])]
    assert [{k:x[k] for k in history[0]} for x in four]==history
    assert v['final']['workspace']['claims']==[q['id'] for q in quotes] and v['final']['workspace']['anchor']==[four[-1]['id'],four[-1]['sequence']]
    assert v['first']['model']=={'requests':1,'accepted':1,'rejected':0} and v['final']['model']=={'requests':2,'accepted':2,'rejected':0}
    clean=v['cleanup']; assert clean['initial']==clean['final'] and clean['shared_unchanged'] and clean['shared_volume_ids_unchanged']
    assert not clean['remaining_labeled'] and not clean['cleanup_failures'] and not v['remaining_member_ws'] and v['external_calls']==0
    print(json.dumps({'status':v['status'],'run':v['run'],'quotes':len(quotes),'container_ids':[before['id'],after['id']],
                      'preserved_shared_containers':len(clean['initial']),'model_fixture_calls':v['final']['model']['accepted']},ensure_ascii=False))


if __name__=='__main__':
    verify(json.loads(Path(sys.argv[1]).read_text(encoding='utf8')))
