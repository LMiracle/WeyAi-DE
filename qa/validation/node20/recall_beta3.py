"""Read-only proof from worker ledgers plus authenticated turns in disposable beta2 projects."""
import json,os,secrets,subprocess as sp,sys,time,urllib.request as http
from pathlib import Path
project=os.environ['DE_PROJECT'];assert project.startswith(('debeta2','derc2','derc3'))
tenant,member,employee=json.loads(Path('ids').read_bytes())

def docker(*args,data=None):return sp.check_output(['docker',*args],input=data,timeout=25).decode().strip()
def cid(role):
    result=docker('ps','-q','--filter','label=com.docker.compose.project='+project,'--filter','label=com.docker.compose.service='+role)
    assert len(result)==12
    return result
worker=cid('worker1');server=cid('server');fixture=os.environ['QA_FIXTURE']
assert docker('inspect','-f','{{index .Config.Labels "qa.scope"}}',fixture)==project
ip=docker('inspect','-f','{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}',fixture)
assert docker('exec',worker,'python3','-IB','-c','import socket;print(socket.gethostbyname("host.docker.internal"))')==ip,'model route not isolated'

def read():
    return json.loads(docker('exec',worker,'python3','-IB','-c','''import json,sqlite3,pathlib,hashlib
folder=pathlib.Path('/data/employee');memory=folder/'dsh-state'/'memos'
def rows(f,sql):
 with sqlite3.connect(f.as_uri()+'?mode=ro',uri=True) as d:return d.execute(sql).fetchall()
ledger=folder/'requests.sqlite'
receipts=rows(ledger,'select c.mid,c.reserved,r.incoming,r.outgoing from claims c left join receipts16 r on c.mid=r.mid order by c.rowid')
traces=[row for f in memory.rglob('memory.db') for row in rows(f,'select session_id,length(vec_summary),ts from traces order by ts')]
jobs=[row for f in memory.glob('*.sqlite') for row in rows(f,'select mid,question is null,failures from jobs order by stamp')]
print(json.dumps(dict(receipts=receipts,traces=traces,jobs=jobs,inbox=rows(ledger,'select mid from direct_inbox order by rowid'))))'''))

def chat(op,**kw):
    return json.loads(docker('exec','-i',server,'python3','-IB','-c','''import json,sys,os,urllib.request as h
op,b=json.load(sys.stdin);print(json.dumps(json.load(h.urlopen(h.Request('http://im:8080/'+op,json.dumps(b).encode(),{'Content-Type':'application/json','Authorization':'Bearer '+os.environ['DE_INTERNAL_TOKEN']}),timeout=8))))''',data=json.dumps([op,dict(tenant=tenant,member=member,employee=employee,**kw)]).encode()))

def calls():return docker('exec',fixture,'python3','-IB','-c','from pathlib import Path;p=Path("/tmp/qa-calls");print(p.read_text() if p.exists() else "")').splitlines()
session=''
def post(op,**args):
    req=http.Request('http://127.0.0.1:29871/api/'+op,json.dumps(args).encode(),{'Content-Type':'application/json','Authorization':'Bearer '+session})
    return json.load(http.urlopen(req,timeout=40))

def control(op,**kw):return post(op,tenantId=tenant,id=employee,**kw)

def turn(text,expected,n):
    mid=chat('send',text=text)['id'];end=time.monotonic()+60
    while time.monotonic()<end:
        answers=[row for row in chat('history')['rows'] if row['quote']==mid and row['author']==employee]
        if answers:break
        time.sleep(.6)
    assert len(answers)==1 and answers[0]['body']==expected,(len(answers),calls(),control('inspect').get('errorCode'))
    while time.monotonic()<end:
        record=read()
        if len(record['traces'])==n and len(record['jobs'])==n and all(r[1] and not r[2] for r in record['jobs']):break
        time.sleep(.5)
    assert len(record['traces'])==n and all(x[1]==4096 for x in record['traces']),record
    assert len(record['jobs'])==n and record['jobs'][-1]==[mid,1,0],record
    assert len(record['receipts'])==n and record['receipts'][-1][0]==mid and record['receipts'][-1][2:]==[5,3],record
    assert record['inbox'][-1]==[mid];state=control('inspect');assert state['used']==n and state['tokens']==dict(input=5*n,output=3*n,missing=0),state['tokens']
    return record

session=post('login',username='admin',password=sys.stdin.read())['session']
if sys.argv[1]=='rollback':
    marker,before=json.loads(Path('post-upgrade').read_text())
    assert read()==before and not calls(),'new memory or billing lost'
    if project.startswith('derc2'):
        assert docker('inspect','-f','{{.Image}}',worker)=='sha256:8b32703fff557f083a05084e2681faec5422a3971faa2b55d73955900e7d6937'
        assert docker('inspect','-f','{{.Image}}',server)=='sha256:8648a6eab10b0342e21e8381b9e134d80b96e8d0e4189aea65c82ced6765eef4'
        cp=control('inspect')['recoveryCheckpoint'];assert cp['claims']==2 and cp['missing']==0
    else:assert 'recoveryCheckpoint' not in control('inspect'),'not the original Worker'
    rows=chat('history')['rows']
    for claim in before['receipts']:
        assert len([r for r in rows if r['quote']==claim[0] and r['author']==employee])==1
    control('resume');time.sleep(3);assert not calls() and read()==before,'replayed charged turn'
    current=turn('海棠项目的验收代号是什么？请只回复代号。',marker,3)
    assert current['receipts'][:2]==before['receipts'] and calls()==['recall']
    control('pause');print('PASS old binary, both earlier DM receipts intact, no replay, new recall after rollback')
elif sys.argv[1]=='seed':
    marker='HT'+secrets.token_hex(6).upper();control('resume')
    record=turn('请记住：海棠项目的验收代号是'+marker+'。请回复已记录。','已记录',1)
    assert calls()==['seed'];control('pause')
    for rev,skill in enumerate(['skill:sales-handoff@1.1.0','']):control('switchSkill',revision=rev,skill=skill)
    Path('baseline').write_text(json.dumps([marker,record]));print('PASS initial memory, vector, receipt, switched SDK session')
else:
    marker,before=json.loads(Path('baseline').read_text());assert read()==before and not calls(),'restored ledger or memory drift'
    control('resume');time.sleep(3);assert not calls() and read()==before,'unexpected replay'
    current=turn('海棠项目的验收代号是什么？请只回复代号。',marker,2)
    assert current['receipts'][:1]==before['receipts'] and current['traces'][0]==before['traces'][0]
    assert len({r[0] for r in current['traces']})==2 and calls()==['recall']
    control('pause')
    if sys.argv[1]=='upgrade':
        cp=control('inspect')['recoveryCheckpoint'];assert cp['schema']==1 and cp['claims']==2 and cp['missing']==0
        Path('post-upgrade').write_text(json.dumps([marker,current]))
        for rev,skill in enumerate(['skill:sales-handoff@1.1.0',''],2):control('switchSkill',revision=rev,skill=skill)
        print('PASS upgraded checkpoint',cp)
    print('PASS independent session, original receipt unchanged, no replay, memory-only recall, two metered turns')
post('logout')
