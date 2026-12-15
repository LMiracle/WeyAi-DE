"""Read-only G03 auditor; never start IM, dispatch a turn or consume model quota."""
import csv,hashlib,json,sys,zipfile
from datetime import datetime
from pathlib import Path
from uuid import UUID
ROOT=Path(__file__).resolve().parents[3]
USER='A-backup';PEER='A-peer';SA='A-sales';ASK='销售，请统计本周销售。';BASIS='本周统计口径讨论';CORRECTION='更正：请改看上周，本周销售数不要发布。';EDITED='撤回本周口径；本条不需要答复。'
def dig(b):return hashlib.sha256(b).hexdigest()
def jd(o):return dig(json.dumps(o,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode())
def rawrows(rows):return [{k:v for k,v in x.items() if k!='seq'} for x in rows]
def same_views(views,rows):assert views=={USER:rawrows(rows),PEER:rawrows(rows)}
def audit(r):
    assert __debug__ and r['exit']==0 and r['cleanup_verified'] and r['sources_unchanged'] and r['mode']=='accept' and 'error' not in r
    v=r['result'];assert v['status']=='G03_INSTALLED_TOOL_INVALIDATION' and v['model']=='scripted-loopback' and v['signed_finance'] is False and v['base_target']['employee']==SA
    room=v['im_group'];seat=v['seat'];cfg=v['cfg'];s=seat['readback_sha256'];assert s==seat['source_sha256'] and seat['origin_sales_release_sha256']==v['release'] and seat['uid']>0 and v['ready']==dict(event='ready',employee=SA,computer=seat['computer']) and cfg['employee']==SA and cfg['group']==room and cfg['human']==USER
    assert s['/cfg/seat.json']==jd(cfg) and s['/app/g01-device.mjs']==r['sources']['de-client/group/g01-device.mjs'] and s['/app/turn.py']==r['sources']['de-client/group/g02-turn.py']
    for arc,prefix,key in [('verify13-bundle-20261208T145408Z-2b6a14/artifact/candidate.zip','active','runtime_archive'),('verify13-installed-211004c2b9c85815/layer/employee.zip','app','employee_archive')]:
        file=ROOT/'qa/evidence'/arc
        with file.open('rb') as f:assert hashlib.file_digest(f,'sha256').hexdigest()==v[key]
        with zipfile.ZipFile(file) as z:
            names=[n for n in z.namelist() if n not in ('manifest.json','manifest.sig','employee.py')];assert len(names)==(3 if prefix=='active' else 1)
            for name in names:
                with z.open(name) as f:assert hashlib.file_digest(f,'sha256').hexdigest()==s['/opt/weyai-de/running/'+prefix+'/'+name]
    sid='de-'+jd(['A',SA,room])[:24];scope=dict(org_id='A',employee_id=SA,instance_id=cfg['instance']);assert s['/de-deployment/binding.json']==jd(dict(scope,session_id=sid)) and s['/de-deployment/grants.json']==jd(dict(scope,revision=1,enabled=True,datasets=['weekly-sales'],week_start='2026-11-30',utc_offset='+08:00'))
    sales=ROOT/'qa/fixtures/sales-week/sales.csv';assert dig(sales.read_bytes())==s['/de-data/sales.csv']==r['sources']['qa/fixtures/sales-week/sales.csv'] and s['/de-data/refunds.csv']==dig(b'refund,order,refunded_at,cny\n')
    start,end=map(datetime.fromisoformat,('2026-11-30T00:00:00+08:00','2026-12-07T00:00:00+08:00'))
    with sales.open(encoding='utf-8-sig',newline='') as f:amount=sum(int(x['cny']) for x in csv.DictReader(f) if start<=datetime.fromisoformat(x['sold_at'])<end)
    expected=jd(dict(sales=amount,refunds=0,net=amount));answer=f'本周销售额{amount}元。'
    obs=r['observations'];assert [o['case'] for o in obs]==['correction','edit','delete','fresh'];seed,=v['seed']['rows'];basis=seed['id'];assert seed==dict(id=basis,room=room,body=BASIS,author=USER,quote=None,seq=1)
    prev=[seed];log=[];calls=set();retired=[];revs={v['seed']['revision']};seq=1;last_ns=0
    def revision(value):assert str(UUID(value))==value and value not in revs;revs.add(value)
    for o in obs:
        case=o['case'];root=o['root'];ev=o['event'];seq+=1;question=dict(id=root,seq=seq,room=room,author=USER,body=ASK,quote=basis)
        assert ev['room']==room and ev['employee']==SA and ev['origin']==root and ev['source'] in ('wake','history-catchup') and ev['session']==sid and ev['model_requests']==2 and ev['sdk_exit']==0
        tool,=ev['calls'];cid=tool['id'];assert cid not in calls and tool==dict(id=cid,result_sha256=expected,read_files=['sales.csv','refunds.csv']);calls.add(cid)
        assert o['provider']==[dict(kind='call',id=cid,clause='请统计本周销售。'),dict(kind='answer',id=cid,result_sha256=expected,answer=answer)];log+=o['provider'];prev=prev+[question]
        if case=='fresh':
            assert ev['action']=='posted' and ev['reply'] and 'invalidation' not in ev;seq+=1;prev.append(dict(id=ev['reply'],seq=seq,room=room,author=SA,body=answer,quote=root));echo=o['echo'];assert (echo['employee'],echo['room'],echo['origin'],echo['action'],echo['calls'],echo['model_requests'])==(SA,room,ev['reply'],'ignored-agent',[],0);continue
        assert root not in retired and o['basis']==basis and o['before']['rows']==prev and ev['action']=='held' and ev['reply'] is None;retired.append(root)
        rev0=o['before']['revision'];rev1=o['after']['revision'];revision(rev0);revision(rev1);state={'correction':'unchanged','edit':'changed','delete':'absent'}[case];assert ev['invalidation']==dict(stage='before_send',origin=state,**{'from':rev0,'to':rev1})
        b=o['barrier'];assert b['call']==cid and b['draft']==answer and b['result_sha256']==expected;ts=[b[k] for k in ('tool_result_ns','commit_read_ns','release_ns','responding_ns','observed_ns')];assert last_ns<ts[0] and all(x<y for x,y in zip(ts,ts[1:]));last_ns=ts[-1]
        if case=='correction':
            seq+=1;assert o['change'] not in (basis,root);prev=prev+[dict(id=o['change'],seq=seq,room=room,author=PEER,body=CORRECTION,quote=basis)]
        elif case=='edit':assert o['change']==root;prev=prev[:-1]+[dict(question,body=EDITED)]
        else:assert o['change']==root;prev=prev[:-1]
        assert o['after']['rows']==prev and o['after']==o['after_held'];same_views(o['views_before_release'],prev)
    assert v['provider']==log and len(calls)==4 and v['dm']==[] and v['final']['rows']==prev and len(set(x['id'] for x in prev))==len(prev);revision(v['final']['revision']);same_views(v['views'],prev)
    posted=[x for x in prev if x['author']==SA];assert len(posted)==1 and posted[0]['quote']==obs[-1]['root'] and not any(x['quote'] in retired for x in posted)
    return dict(retired_drafts=len(retired),old_replies=0,tool_calls=len(calls),provider_requests=len(log),fresh_replies=len(posted),fresh_sales=amount,sql_group_rows=len(prev),scope_clean=True)
if __name__=='__main__':print(json.dumps(audit(json.loads(Path(sys.argv[1]).read_bytes()))))
