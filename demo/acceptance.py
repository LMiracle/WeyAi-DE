"""Joined D1-D3 check against the operator HTTP interface. Archive only synthetic observations."""
import csv
import hashlib
import json
import re
import secrets
import sys
import threading
import time
from contextlib import closing
from datetime import datetime
from http.client import HTTPConnection
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import launch

ACTOR='A-requester'; OWNER='A-peer'; BYSTANDER='A-backup'; EMPLOYEE='A-sales'
DIRECT='汇总本周销售，按退款日扣除。'; ASK='本周销售净额是多少？'; CONFIRM='按退款日扣除'

def oracle():
    data=launch.ROOT/'qa/fixtures/sales-week';begin,end=(datetime.fromisoformat(x) for x in ('2026-11-30T00:00:00+08:00','2026-12-07T00:00:00+08:00'))
    def total(n,field):
        with (data/n).open(encoding='utf-8-sig',newline='') as f:return sum(int(r['cny']) for r in csv.DictReader(f) if begin<=datetime.fromisoformat(r[field])<end)
    sales,refund=total('sales.csv','sold_at'),total('refunds.csv','refunded_at');return sales,refund,sales-refund

def wait(read,check,tag,timeout=95):
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        v=read();match=check(v)
        if match:return match
        time.sleep(.4)
    raise ValueError(tag)

def audit_run(seat,srv,obs):
    def api(op,**kw):
        with closing(HTTPConnection('127.0.0.1',srv.server_port,timeout=200)) as c:
            c.request('POST','/api',launch.encoded(dict(op=op,**kw)),{'Origin':'http://'+srv.hostport,'Content-Type':'application/json'});r=c.getresponse();o=json.loads(r.read())
        if not o.get('ok'):raise ValueError(o.get('error','API_FAILURE'))
        return o['data']
    def rows(actor):return api('history',actor=actor)['rows']
    def send(actor,text,quote=None):return api('send',actor=actor,body=text,quote=quote)['id']
    def reply(actor,source):return wait(lambda:rows(actor),lambda rs:next((r for r in rs if r['author']==EMPLOYEE and r['quote']==source),None),'NO_REPLY_TO_ORIGIN')
    def calls(n):return wait(lambda:api('state'),lambda s:s if s['online'] and s['tool_calls']==n else None,'UNEXPECTED_NATIVE_TOOL_COUNT',10)
    def stage(x):obs['stage']=x;print('STAGE',x,flush=True)
    stage('draft');assert api('state')['phase']=='draft';saved=api('save',owner=OWNER);assert saved['owner']==OWNER
    rev=saved['revision'];assert api('approve',revision=rev)['phase']=='approved';stage('deploy')
    d=api('deploy',revision=rev);assert d['phase']=='online' and d['installed'] and d['owner']==OWNER and d['online'] and d['tool_calls']==0 and d['release'];assert api('deploy',revision=rev)['release']==d['release'];obs['release']=d['release'];obs['mode']=d['mode']
    stage('direct');root=send(OWNER,DIRECT);r=reply(OWNER,root);sales,refund,net=oracle();assert all(str(n) in r['body'] for n in (sales,refund,net));calls(1)
    stage('clarify');origin=send(ACTOR,ASK);asked=wait(lambda:rows(OWNER),lambda rs:next((m for m in rs if m['author']==EMPLOYEE and m['id']!=r['id'] and '退款' in m['body']),None),'NO_OWNER_QUESTION');assert not any(m['author']==EMPLOYEE and str(net) in m['body'] for m in rows(ACTOR));assert rows(BYSTANDER)==[];calls(1)
    stage('confirmation');ack=send(OWNER,CONFIRM,asked['id']);answer=reply(ACTOR,origin);assert str(net) in answer['body'];ackrow=reply(OWNER,ack);calls(2);assert rows(BYSTANDER)==[]
    stage('readback');sql=seat.call({'op':'_audit'})['data'];views={a:rows(a) for a in (OWNER,ACTOR,BYSTANDER)};assert sql['rooms']==views and all('O0' not in m['body'] for rs in views.values() for m in rs)
    obs.update(rooms=views,tool_calls=2,inputs=dict(direct=root,new=origin,clarification=asked['id'],confirmation=ack),responses=dict(direct=r['id'],origin=answer['id'],owner=ackrow['id']),oracle={'sales':sales,'refunds':refund,'net':net},sql_matches_views=True,online=sql['state']['online'],deployment={k:v for k,v in sql['deployment'].items() if k in ('owner','release','addon_sha256','employee_sha256','apply_count','transport')},worker={k:v for k,v in sql['worker'].items() if k in ('online','mode','tool_calls','device','last_call_id','completed')});obs['stage']='complete'

def main():
    assert __debug__;dest=launch.ROOT/'qa/evidence'/('sales-demo-'+secrets.token_hex(8));dest.mkdir();print(dest,flush=True);obs={'status':'FAIL','external_model_calls':0};s=None
    try:
        with launch.environment() as s,launch.Http(('127.0.0.1',0),launch.Page) as srv:
            srv.hostport=f'127.0.0.1:{srv.server_port}';srv.seat=s;srv.stopping=threading.Event();thread=threading.Thread(target=srv.serve_forever,daemon=True);thread.start()
            try:audit_run(s,srv,obs)
            except Exception:
                if not s.broken:
                    state=s.call({'op':'state'});obs['last_state']=state.get('data',{})
                raise
            finally:srv.shutdown();thread.join(5)
        assert s.cleaned;obs['status']='PASS'
    except Exception as e:
        v=str(e);obs['error']=v if re.fullmatch(r'[\w.:@-]{1,128}',v,re.ASCII) else type(e).__name__;raise
    finally:
        obs['scope']=s.unit if s else None;obs['cleanup_verified']=bool(s and s.cleaned);obs['source_snapshot']={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in launch.HERE.iterdir() if p.is_file() and p.suffix in ('.py','.html')};(dest/'receipt.json').write_text(json.dumps(obs,ensure_ascii=False,indent=2)+'\n',encoding='utf8');print(obs['status'],obs.get('stage'),obs.get('error',''),flush=True)

if __name__=='__main__':main()
