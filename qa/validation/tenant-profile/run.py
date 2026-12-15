"""One localhost control -> nonroot WSL target smoke. No IM, model, or existing seat."""
import argparse, hashlib, io, json, os, re, subprocess, sys, tempfile, threading, zipfile
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT/'de-server/tenant'))
from employees import Employees
from web import make_server


def run(user):
    from tenant_delivery import Delivery, WslTarget
    wsl=str(Path(os.environ['SystemRoot'])/'System32/wsl.exe');prefix=[wsl,'-d','Ubuntu-22.04','-u',user,'--exec'];base=subprocess.check_output(prefix+['/usr/bin/mktemp','-d','/tmp/weyde-profile-XXXXXXXXXX']).decode().strip();assert re.fullmatch('/tmp/weyde-profile-[A-Za-z0-9]{10}',base)
    try:
        with tempfile.TemporaryDirectory(prefix='de-profile-',dir=ROOT/'qa') as tmp:
            s=Employees(Path(tmp)/'tenant.sqlite');s.provision('alpha','样例甲','workspace-a','operator');s.resource('alpha','owner','contact','负责人');s.resource('alpha','host','seat','测试机');tx=Delivery(s,WslTarget(user,base=base))
            http,grant=make_server(s,'operator',0,delivery=tx);th=threading.Thread(target=http.serve_forever,daemon=True);th.start();port=http.server_port;cookie=''
            def req(path,data=None,expect=200):
                with closing(HTTPConnection('127.0.0.1',port,timeout=35)) as c:
                    headers={'Origin':f'http://127.0.0.1:{port}','Cookie':cookie,'Content-Type':'application/json'};c.request('GET' if data is None else 'POST',path,None if data is None else json.dumps(data),headers);r=c.getresponse();v=json.loads(r.read());assert r.status==expect,(path,r.status,v);return v,(r.getheader('Set-Cookie') or '').split(';')[0]
            try:
                _,cookie=req('/api/session',{'grant':grant});route='/api/tenants/alpha/employees/sales';p=dict(name='销售',owner='contact',host='seat',groups=[],skills=[],plugins=[],soul='第一版岗位',agent='回复原问',memory='只作初始种子',rules='只读');req(route,dict(revision=0,profile=p));f,_=req(route+'/freeze',dict(revision=1));sha=f['digest'];req(route+'/deploy',dict(digest=sha),409);tx.authorize('operator','alpha','sales',sha)
                auth=tx.authorize('operator','alpha','sales',sha);raw=json.loads(s.candidate('operator','alpha','sales',sha));body=dict(format='de-signed-onboarding/1',target=auth['target'],config=raw,config_sha256=sha)
                from store import Problem
                try:tx.target.call('apply',auth['target'],1,sha,body=body,signature='00'*64)
                except Problem as e:assert e.code=='SIGNATURE'
                else:raise AssertionError('bad signature was accepted')
                a,_=req(route+'/deploy',dict(digest=sha));assert a['config_sha256']==sha and a['revision']==1 and a['im_online'] is None
                rr,_=req(route+'/deploy',dict(digest=sha));assert rr==a
                from runtime_gate import RuntimeGate
                RuntimeGate(tx).register('operator','alpha','sales',sha,'comp-smoke','room-smoke','https://im.example.invalid/')
                off,_=req(route+'/presence/'+sha);assert off=={'im_online':None,'chat_available':False};req(route+'/chat/'+sha,expect=409)
                detail,_=req(route);assert detail['delivery']['state']=='config_installed' and detail['delivery']['observed']==a
                assert a['files']['SOUL.md']==hashlib.sha256(p['soul'].encode()).hexdigest();s.provision('beta','样例乙','workspace-b','other');req('/api/tenants/beta/employees/sales/deploy',dict(digest=sha),404)
                p['soul']='第二版岗位';req(route,dict(revision=1,profile=p));f2,_=req(route+'/freeze',dict(revision=2));req(route+'/deploy',dict(digest=sha),409);tx.authorize('operator','alpha','sales',f2['digest']);a2,_=req(route+'/deploy',dict(digest=f2['digest']));assert a2['revision']==2 and a2['files']['SOUL.md']==hashlib.sha256(p['soul'].encode()).hexdigest();print('PASS: HTTP freeze -> independent WSL authorization -> signed install -> fresh process readback; revisions 1 and 2; repeat inspect; stale and foreign denied; IM not started')
            finally:http.shutdown();th.join();http.server_close()
    finally:
        subprocess.run(prefix+['/bin/rm','-rf','--',base],check=True);subprocess.run(prefix+['/usr/bin/test','!','-e',base],check=True)
if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('--user',required=True);run(ap.parse_args().user)
