"""Read-only auditor. Recompute fixture totals, match HTTP/tool/SQL/employee IDs; never start a seat."""
import csv,hashlib,json,re,sys
from datetime import datetime
from pathlib import Path
H=Path(__file__).resolve().parent;ROOT=H.parents[2];IDS=('A-sales','A-finance')

def sha(obj):return hashlib.sha256(json.dumps(obj,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()

def oracle():
    folder=ROOT/'qa/fixtures/sales-week';start,end=map(datetime.fromisoformat,('2026-11-30T00:00:00+08:00','2026-12-07T00:00:00+08:00'))
    def total(name,ts):
        with (folder/(name+'.csv')).open(encoding='utf-8-sig',newline='') as f:return sum(int(x['cny']) for x in csv.DictReader(f) if start<=datetime.fromisoformat(x[ts])<end)
    sales,refunds=total('sales','sold_at'),total('refunds','refunded_at');return dict(sales=sales,refunds=refunds,net=sales-refunds)

def audit(path):
    assert __debug__;r=json.loads(path.read_bytes());assert r['mode']=='accept' and r['exit']==0 and r['sources_unchanged'] is True and r['cleanup_verified'] is True and 'error' not in r,'NOT_ACCEPTANCE_RECEIPT'
    v=r['result'];assert v['status']=='G01_TWO_SEAT_EXECUTED' and not v['formal_release'] and v['model']=='scripted-loopback' and v['base_target']['employee']==IDS[0];assert set(v['devices'])==set(IDS) and len(set(v['devices'].values()))==2
    assert v['sql_dm']==v['private_view'] and v['sql_group']==v['member_views']['A-peer']==v['member_views']['A-backup'] and v['dm']!=v['group'];truth=oracle();d=sha(truth);greet='你好，我是销售。';money=f"本周退款{truth['refunds']}元。"
    matrix=[('dm','你好','A-sales',greet),('mention','@A-finance 请核对本周退款。','A-finance',money),('vocative','财务，帮我核对本周退款。','A-finance',money),('human','@A-peer 请核对本周退款。',None,None),('statement','这份表是财务做的',None,None)]
    assert len(r['observations'])==len(matrix);all_rows={v['dm']:[],v['group']:[]};logs={k:[] for k in IDS};calls=set();summary=[]
    for ob,(case,text,who,expected) in zip(r['observations'],matrix,strict=True):
        room=v['dm' if case=='dm' else 'group'];root=ob['origin'];rows=ob['sql_delta'];assert (ob['case'],ob['text'],ob['room'])==(case,text,room) and rows[0]==dict(id=root,room=room,body=text,author='A-backup',quote=None);all_rows[room]+=rows
        dev=ob['devices'];audience=IDS[:1] if case=='dm' else IDS;assert set(dev)==set(audience) and len(rows)==1+bool(who) and set(ob['providers'])==set(IDS);info={'case':case,'model':{},'tool':{},'source':{}}
        for emp in IDS:
            http=ob['providers'][emp];logs[emp].extend(http);info['model'][emp]=len(http);info['tool'][emp]=0
            if emp not in dev:assert http==[];continue
            ev=dev[emp];assert (ev['employee'],ev['origin'],ev['room'],ev['model_requests'])==(emp,root,room,len(http)) and ev['source'] in ('wake','history-catchup');info['source'][emp]=ev['source']
            if emp!=who:assert (ev['action'],ev['calls'],ev['reply'],http)==('yield',[],None,[]);continue
            assert ev['action']=='posted' and ev['sdk_exit']==0 and ev['session']=='de-'+sha(['A',emp,room])[:24] and rows[1]==dict(id=ev['reply'],author=emp,body=expected,room=room,quote=root)
            if case=='dm':assert ev['calls']==[] and http==[dict(kind='greeting')];continue
            assert [x['kind'] for x in http]==['call','answer'] and len(ev['calls'])==1
            c=ev['calls'][0];cid=c['id'];assert cid==http[0]['id']==http[1]['id'] and cid not in calls and http[1]['answer']==expected and c['result_sha256']==http[1]['result_sha256']==d and c['read_files']==['sales.csv','refunds.csv'];calls.add(cid);info['tool'][emp]=1
        summary.append(info)
    assert all_rows[v['dm']]==v['sql_dm'] and all_rows[v['group']]==v['sql_group'] and v['provider_logs']==logs and len(calls)==2
    ids=[x['id'] for rows in all_rows.values() for x in rows];assert len(set(ids))==len(ids),'DUPLICATE_ROW';assert {p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in r['sources'] if p.endswith(('/sales.csv','/refunds.csv'))}=={p:h for p,h in r['sources'].items() if p.endswith(('/sales.csv','/refunds.csv'))};return dict(cases=summary,sql_group=len(v['sql_group']),sql_dm=len(v['sql_dm']),truth=truth,distinct_native_calls=len(calls),cleanup=True)

if __name__=='__main__':print(json.dumps(audit(Path(sys.argv[1])),ensure_ascii=False,indent=2))
