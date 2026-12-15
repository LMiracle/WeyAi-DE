"""Independent G02 receipt audit. No service startup; no inference; no writes."""
from pathlib import Path
from hashlib import sha256,file_digest
import csv,io,json,re,sys,zipfile
from datetime import datetime
H=Path(__file__).resolve().parent;ROOT=H.parents[2];IDS=('A-sales','A-finance');HUMAN='A-backup';OTH='A-peer'
def canonical(o):return json.dumps(o,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()
def digest(b):return sha256(b).hexdigest()
def jhash(o):return digest(canonical(o))
def amounts(src):
    a,b=(datetime.fromisoformat(t) for t in ('2026-11-30T00:00:00+08:00','2026-12-07T00:00:00+08:00'))
    return {k:sum(int(row['cny']) for row in csv.DictReader(io.StringIO(data.decode('utf-8-sig'))) if a<=datetime.fromisoformat(row['sold_at' if k=='sales' else 'refunded_at'])<b) for k,data in src.items()}

def audit(r):
    assert __debug__ and r['mode']=='accept' and r['exit']==0 and r['sources_unchanged'] and r['cleanup_verified'] and not r.get('error'),'NOT_ACCEPTED'
    v=r['result'];assert v['status']=='G02_NATIVE_GROUP' and v['model']=='scripted-loopback' and v['formal_release'] is False and v['base_target']['employee']==IDS[0] and len(set(v['devices'].values()))==2
    tables={k:(ROOT/f'qa/fixtures/sales-week/{k}.csv').read_bytes() for k in ('sales','refunds')}; totals=amounts(tables); cases=[('split','销售，请统计本周销售；财务，请核对本周退款。',('posted','posted')),('role','运营，请核对本周退款。',('clarified','yield')),('unclear','你们谁来核对本周退款？',('clarified','yield')),('chatter','大家辛苦了，周末愉快！',('yield','yield')),('after','财务，请核对本周退款。',('yield','posted'))]
    room=v['room'];ss=v['seats'];records={e:[] for e in IDS};seen=set();journal=[];echoes=0;clarifications=0;counts=[]
    assert set(ss)==set(v['devices'])==set(IDS) and ss[IDS[0]]['uid']!=ss[IDS[1]]['uid'] and all(ss[IDS[0]]['namespaces'][k]!=ss[IDS[1]]['namespaces'][k] for k in ('pid','mnt'))
    for e in IDS:
        s=ss[e];cfg=v['configs'][e];sid='de-'+jhash(['A',e,room])[:24];assert s['computer']==v['devices'][e] and s['origin_sales_release_sha256']==v['base_release'] and s['source_sha256']==s['readback_sha256'];hashes=s['readback_sha256'];scope={'org_id':'A','employee_id':e,'instance_id':cfg['instance']}
        assert hashes['/cfg/seat.json']==jhash(cfg) and cfg['org']=='A' and cfg['employee']==e and cfg['group']==room and cfg['human']==HUMAN
        assert hashes['/cfg/cooperation.json']==jhash(dict(org='A',group=room,contact=IDS[0],audience=[*IDS,HUMAN,OTH]))
        assert hashes['/de-deployment/binding.json']==jhash(dict(scope,session_id=sid)) and hashes['/de-deployment/grants.json']==jhash(dict(scope,revision=1,enabled=True,datasets=['weekly-sales'],week_start='2026-11-30',utc_offset='+08:00'))
        expected=tables.copy()
        if e==IDS[0]:expected['refunds']=b'refund,order,refunded_at,cny\n'
        else:
            rows=list(csv.reader(io.StringIO(tables['sales'].decode('utf-8-sig'))));expected['sales']=('\n'.join([','.join(rows[0]),*[','.join(row[:3]+['0']) for row in rows[1:]]])+'\n').encode()
        assert all(hashes['/de-data/'+k+'.csv']==digest(b) for k,b in expected.items()) and {n for n in hashes if n.startswith('/de-data/')}=={'/de-data/sales.csv','/de-data/refunds.csv'}
        assert all(hashes['/app/'+n]==r['sources'][src] for n,src in {'turn.py':'de-client/group/g02-turn.py',**{k:'de-client/group/'+k for k in ('g01-turn.py','g02-device.mjs','g01-device.mjs','addressing.mjs','cooperation.mjs')}}.items())
    for arc,sub,k in [('verify13-bundle-20261208T145408Z-2b6a14/artifact/candidate.zip','active','runtime_archive'),('verify13-installed-211004c2b9c85815/layer/employee.zip','app','employee_archive')]:
        path=ROOT/'qa/evidence'/arc
        with path.open('rb') as f: assert file_digest(f,'sha256').hexdigest()==v[k]
        with zipfile.ZipFile(path) as z:
            names=[n for n in z.namelist() if n not in ('manifest.json','manifest.sig','employee.py')];assert len(names)==(3 if sub=='active' else 1)
            for n in names:
                with z.open(n) as f:h=file_digest(f,'sha256').hexdigest()
                assert all(ss[e]['readback_sha256'][f'/opt/weyai-de/running/{sub}/{n}']==h for e in IDS)
    assert len(r['observations'])==len(cases)
    for ob,(name,text,actions) in zip(r['observations'],cases,strict=True):
        assert ob['case']==name;root=ob['origin'];rows=ob['sql'];assert rows[0]==dict(id=root,author=HUMAN,room=room,body=text,quote=None);journal+=rows
        assert [m['author'] for m in rows[1:]]==[e for e,a in zip(IDS,actions) if a!='yield'];counter={}
        for e,action in zip(IDS,actions):
            entry,*rest=ob['events'][e];http=ob['providers'][e];records[e]+=http;counter[e]=len(entry['calls']);assert (entry['origin'],entry['employee'],entry['room'],entry['action'],entry['model_requests'])==(root,e,room,action,len(http))
            assert entry['source'] in ('wake','history-catchup');assert [x['origin'] for x in rest]==[m['id'] for m in rows[1:]]
            for echo in rest:
                assert (echo['employee'],echo['room'],echo['action'],echo['calls'],echo['model_requests'],echo['reply'],echo['sdk_exit'])==(e,room,'ignored-agent',[],0,None,None);echoes+=1
            if action=='yield':assert http==entry['calls']==[] and entry['reply'] is None;continue
            message=next(m for m in rows[1:] if m['author']==e);assert message['quote']==root and message['id']==entry['reply'] and message['room']==room
            if action=='clarified':assert e==IDS[0] and message['body']=='这项工作需要销售还是财务处理？请指定一位。' and http==entry['calls']==[];clarifications+=1;continue
            assert entry['sdk_exit']==0 and entry['session']=='de-'+jhash(['A',e,room])[:24];c,=entry['calls'];request,response=http;metric='sales' if e==IDS[0] else 'refunds';m=totals[metric];expected={'sales':m if e==IDS[0] else 0,'refunds':m if e==IDS[1] else 0};expected['net']=expected['sales']-expected['refunds'];answer='本周'+('销售额' if e==IDS[0] else '退款额')+str(m)+'元。'
            assert c['id'] not in seen and request==dict(kind='call',id=c['id'],clause='请统计本周销售' if e==IDS[0] else '请核对本周退款。');seen.add(c['id']);assert response==dict(kind='answer',id=c['id'],result_sha256=jhash(expected),answer=answer) and c['result_sha256']==jhash(expected) and c['read_files']==['sales.csv','refunds.csv'] and message['body']==answer
        counts.append((name,counter))
    assert v['sql_dm']==[] and journal==v['sql']==v['member_views'][HUMAN]==v['member_views'][OTH] and len({x['id'] for x in journal})==len(journal) and v['provider_logs']==records
    return dict(cases=counts,amounts=totals,unique_tool_calls=len(seen),ignored_agent_observations=echoes,clarifications=clarifications,group_sql_rows=len(journal),cleanup=True)
if __name__=='__main__':print(json.dumps(audit(json.loads(Path(sys.argv[1]).read_bytes())),ensure_ascii=True))
