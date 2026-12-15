"""Drive the interactive demo, then reconcile the same seat with its own SQL, signed install and DSH proofs."""
import hashlib
import json
from pathlib import Path
import re
import secrets
import subprocess
import sys
import threading
sys.path.insert(0,str(Path(__file__).resolve().parent))
import launch
from acceptance import oracle

def h(b):return hashlib.sha256(b).hexdigest()

def reconcile(ui,a):
    st,work,dep=a['state'],a['worker'],a['deployment']
    assert ui['status']=='PASS' and ui['profile_removed'] and a['rooms']==ui['views']
    assert st['online'] and st['installed'] and st['approval']==ui['release']==st['release']==dep['installed_digest']==dep['approval_digest']
    assert st['owner']==dep['actual_install']['config_owner']=='A-peer' and st['revision']==1 and dep['apply_count']==1
    assert (a['binding']['org'],a['binding']['employee'],a['binding']['device'],a['binding']['heartbeat'])==('A','A-sales',work['device'],True) and a['binding']['assignment']
    assert a['rooms']['A-backup']==[] and list(map(len,(a['rooms']['A-peer'],a['rooms']['A-requester'])))==[5,2]
    assert ui['tools']==work['tool_calls']==2 and len({c['call_id'] for c in work['calls']})==2
    sales,refunds,net=oracle(); data=dict(sales=sales,refunds=refunds,net=net)
    expected=h(json.dumps(data,sort_keys=True,separators=(',',':')).encode());joins=[]
    for role,who,key,call in zip(('direct','requester'),('A-peer','A-requester'),('direct','ask'),work['calls'],strict=True):
        m,=[r for r in a['rooms'][who] if r['id']==ui['replies'][role]]
        assert m['quote']==ui['origins'][key] and m['author']=='A-sales' and m['body']==f'本周销售{sales}元，退款{refunds}元，净额{net}元（按退款日扣除）。'
        assert call['view']=='total' and call['reply_sha256']==h(m['body'].encode()) and call['result_sha256']==expected
        joins.append(dict(source=m['quote'],reply=m['id'],call=call['call_id'],result_sha256=expected))
    return dict(oracle=data,tool_to_committed_reply=joins,sql_matches_views=True)

def main():
    assert __debug__;dest=launch.ROOT/'qa/evidence'/('sales-browser-'+secrets.token_hex(8));dest.mkdir();print(dest,flush=True)
    obs={'status':'FAIL','external_model_calls':0};seat=None
    try:
        with launch.environment() as seat, launch.Http(('127.0.0.1',0),launch.Page) as srv:
            srv.hostport=f'127.0.0.1:{srv.server_port}';srv.seat=seat;srv.stopping=threading.Event()
            t=threading.Thread(target=srv.serve_forever,daemon=True);t.start()
            try:
                r=subprocess.run(['node',str(launch.HERE/'browser-driver.mjs'),'demo','http://'+srv.hostport,str(dest)],timeout=460)
                ui=json.loads((dest/'browser.json').read_text('utf8'));obs['browser_exit']=r.returncode
                if r.returncode: raise RuntimeError('BROWSER_RUN_FAILED')
                raw=seat.call({'op':'_audit'});assert raw.get('ok'),raw.get('error');a=raw['data'];obs['checks']=reconcile(ui,a)
                obs.update(state=a['state'],worker=a['worker'],binding=a['binding'],deployment=a['deployment'],rooms=a['rooms'])
            finally:srv.shutdown();t.join(5)
        assert seat.cleaned;obs['status']='PASS'
    finally:
        obs['cleanup_verified']=bool(seat and seat.cleaned);obs['scope']=seat.unit if seat else None
        obs['source_snapshot']={p.name:h(p.read_bytes()) for p in sorted(launch.HERE.iterdir()) if p.suffix in ('.py','.html','.mjs','.cmd')}
        (dest/'receipt.json').write_text(json.dumps(obs,ensure_ascii=False,indent=2)+'\n',encoding='utf8');print(obs['status'],flush=True)

if __name__=='__main__':main()
