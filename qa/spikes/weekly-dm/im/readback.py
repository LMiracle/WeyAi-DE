"""Independent observer: app already exited; new socket connection; BEGIN READ ONLY."""
import csv, hashlib, io, json, re, subprocess, sys
from pathlib import Path

mount=Path(sys.argv[1]); views=json.loads((mount/'home/ids.json').read_bytes())
assert re.fullmatch('[a-f0-9]{16}',sys.argv[2]) and mount.name=='ns-'+sys.argv[2]
r,m=views['requester'],views['manager'];b=views['bOwn']
assert all(re.fullmatch(r'[A-Za-z0-9_-]{1,128}',v) for v in (r['conversation'],m['conversation'],b))
assert len({r['conversation'],m['conversation'],b})==3
args=['setpriv','--reuid=postgres','--regid=postgres','--clear-groups','/usr/lib/postgresql/16/bin/psql','-XAtq','-w','-h',str(mount/'socket'),'-p','35432','-d','t03_test','-v','ON_ERROR_STOP=1']
args+=['-v','r='+r['conversation'],'-v','m='+m['conversation'],'-v','b='+b]
# Neither the paired employee nor the human clients get the oracle files. SQL derives
# numbers independently of the model/fixture answers, with refund-date attribution.
raw_dir=Path('qa/fixtures/sales-week')
for key,digest in [('sales','727d90f0739e42f8c1702bd48d419ed06720bb276c56a85762fa73f519b3a36d'),('refunds','95d4eac6eb4b949e9c8e2739c6d47d7e6f1a9344854f7e2f1c9b9dc5862f7533')]:
    raw=(raw_dir/(key+'.csv')).read_bytes();assert hashlib.sha256(raw).hexdigest()==digest
    args+=['-v',key+'='+json.dumps(list(csv.DictReader(io.StringIO(raw.decode('utf8')))),ensure_ascii=True)]
result=subprocess.run(args+['-f',str(Path(__file__).with_name('readback.sql'))],capture_output=True,check=True,timeout=12)
data=json.loads(result.stdout)
for view,human in [(r,'A-requester'),(m,'A-manager')]:
    assert data['histories'][view['conversation']]=={'members':sorted([human,'A-sales']),'rows':view['rows']}
a,t,f,g=r['rows']; q,c=m['rows']
assert [x['author'] for x in (a,q,c,t,f,g)]==['A-requester','A-sales','A-manager','A-sales','A-requester','A-sales']
assert [x['quote'] for x in (a,q,c,t,f,g)]==[None,None,q['id'],a['id'],None,f['id']]
order=[x['id'] for x in (a,q,c,t,f,g)];assert len(set(order))==6 and data['persistedOrder']==order
assert [data[k] for k in ('bOwnMembers','bOwnPosts','employeePosts','assigned','llmCalls','agentRuns')]==[['B-requester','B-sales'],0,3,1,0,0]
assert c['text']=='是，按退款日，单列退款。 SYNTH-A-MANAGER-ONLY' and 'SYNTH-A-MANAGER-ONLY' not in json.dumps(r,ensure_ascii=False)
# Compare the text already matched to independent SQL rows, by exact metric AND region.
from runpy import run_path
amounts=data['amounts'];check=run_path(str(Path(__file__).with_name('amounts.py')))['check']
assert check(t['text'],g['text'],amounts)
print(json.dumps({'event':'verified','sqlVerified':True,'viewsVerified':True,'namespace':mount.name,'employeePosts':data['employeePosts'],'assignedDevices':data['assigned'],'cumoraLlmCalls':0,'cumoraAgentRuns':0,'persistedOrder':order,'views':views,'question_id':q['id'],'reply_to':c['quote'],'amountsCNY':amounts,'memberHistory':200,'sameOrgNonmemberHistory':404,'orgBHistory':404,'orgBOwnHistory':200,'orgBOwnPosts':0},ensure_ascii=True),flush=True)
