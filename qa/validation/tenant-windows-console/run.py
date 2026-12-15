"""Windows product console -> real signed WslTarget install, no IM or model starts."""
import argparse, hashlib, json, os, re, secrets, shutil, subprocess, sys, tempfile, threading, time
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path

HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];sys.path.insert(0,str(ROOT/'de-server/tenant'))
from employees import Employees
from tenant_delivery import Delivery,WslTarget
from web import make_server


def main(user,missing_starter=False,missing_pair=False):
    assert not (missing_starter and missing_pair)
    if os.name!='nt' or not __debug__ or not re.fullmatch('[a-z_][a-z0-9_-]{0,30}',user) or user=='root':raise ValueError('WINDOWS_NONROOT_REQUIRED')
    key=secrets.token_hex(8);out=HERE/'evidence'/key;out.mkdir(parents=True,exist_ok=False)
    rec={'status':'FAIL','run':key,'missing_starter_test':missing_starter,'missing_pair_test':missing_pair,'boundaries':'Windows Chrome + real WslTarget. Private temporary install base. No worker, IM, or model.'}
    cmd=[str(Path(os.environ['SystemRoot'])/'System32/wsl.exe'),'-d','Ubuntu-22.04','-u',user,'--exec']
    def guest(*args):return subprocess.check_output(cmd+list(args),timeout=20).decode().strip()
    base=guest('/usr/bin/mktemp','-d','/tmp/weyde-profile-XXXXXXXXXX');assert re.fullmatch('/tmp/weyde-profile-[A-Za-z0-9]{10}',base)
    try:
        with tempfile.TemporaryDirectory(dir=ROOT/'qa',prefix='console-seat-') as tmp:
            temp=Path(tmp);s=Employees(temp/'tenant.sqlite');org='org-'+key;emp='sales-'+key;host='wsl-test';owner='sales-owner';workspace='team-'+key;actor='operator';name='销售员工 '+key;soul='本轮签名岗位 '+key
            s.provision('demo-empty','A 样例','empty-workspace',actor);s.provision(org,'B 测试企业',workspace,actor);s.resource(org,'host',host,'隔离主机');s.resource(org,'owner',owner,'业务负责人');
            peer=WslTarget(user,base=base);d=Delivery(s,peer);http,grant=make_server(s,actor,0,delivery=d);server=threading.Thread(target=http.serve_forever,daemon=True);server.start();stop=threading.Event();errors=[]
            def approve():
                try:
                    while not stop.wait(.1):
                        with s.tx() as db:row=db.execute('SELECT sha FROM candidates WHERE org=? AND id=? AND rev=1',(org,emp)).fetchone()
                        if not row:continue
                        pin=row['sha'];body=json.loads(s.candidate(actor,org,emp,pin));assert body['profile']['name']==name and body['profile']['soul']==soul and body['profile']['owner']==owner and body['profile']['host']==host and body['workspace']==workspace
                        a=d.authorize(actor,org,emp,pin);rec['approved_target']=a['target']
                        if missing_pair:
                            from runtime_gate import RuntimeGate
                            RuntimeGate(d).pairing.allow(actor,org,emp,pin,'https://im.example.invalid')
                        if missing_starter:
                            from runtime_gate import RuntimeGate
                            RuntimeGate(d).prepare(actor,org,emp,pin,'device-'+key,'room-'+key,'https://im.example.invalid')
                        (temp/'approval.json').write_text(json.dumps({'digest':pin}));return
                except Exception as exc:errors.append(type(exc).__name__)
            op=threading.Thread(target=approve);op.start()
            try:
                frame=dict(missing_pair=missing_pair,missing_starter=missing_starter,temp=tmp,origin='http://127.0.0.1:'+str(http.server_port),grant=grant,org=org,workspace=workspace,emp=emp,host=host,owner=owner,name=name,soul=soul)
                run=subprocess.run([shutil.which('node'),str(HERE/'browser.mjs')],input=json.dumps(frame).encode(),capture_output=True,timeout=105)
                assert run.stdout,'DRIVER_OUTPUT';ui=json.loads(run.stdout);rec['ui']=ui
                if run.returncode or ui.get('status')!='PASS':raise ValueError('WINDOWS_UI_'+ui.get('stage','startup'))
                assert not errors and 'approved_target' in rec
                if missing_pair:
                    assert d.status(actor,org,emp)==dict(state='authorized',observed=None)
                    with s.tx() as db:
                        row=tuple(db.execute('SELECT state,request_id FROM pair_intents').fetchone());assert row==('allowed',None)
                        assert not db.execute('SELECT 1 FROM runtime_entries').fetchone() and not db.execute('SELECT 1 FROM runtime_starts').fetchone()
                    slot=hashlib.sha256(json.dumps([org,emp],separators=(',',':')).encode()).hexdigest()
                    probe="import sys,pathlib,sqlite3; slot=pathlib.Path(sys.argv[1])/sys.argv[2]; db=sqlite3.connect((slot/'registration.sqlite').as_uri()+'?mode=ro',uri=True); assert db.execute('select active from seat').fetchone()==(None,); assert not (slot/sys.argv[3]).exists(); print('uninstalled')"
                    assert guest('/usr/bin/python3','-IBc',probe,base,slot,ui['digest'])=='uninstalled'
                    rec.update(status='PASS',pair_state='allowed',room_registered=False,installed=False,started=False);return
                pin=ui['digest'];obs=d.status(actor,org,emp);assert obs['state']=='config_installed' and obs['observed']['target']==rec['approved_target'] and obs['observed']['config_sha256']==pin and obs['observed']['im_online'] is None;rec['observed']=obs['observed']
                # Independent target-side cold read. Does not use Delivery.inspect or manufacture a heartbeat.
                probe="import json,sys,pathlib,hashlib,sqlite3,os; b=pathlib.Path(sys.argv[1]);k=hashlib.sha256(json.dumps(sys.argv[2:4],separators=(',',':')).encode()).hexdigest();slot=b/k; db=sqlite3.connect((slot/'registration.sqlite').as_uri()+'?mode=ro',uri=True); reg,pin=db.execute('select reg,active from seat').fetchone(); raw=(slot/pin/'onboarding-config.json').read_bytes();print(json.dumps(dict(target=json.loads(reg)['target'],pin=pin,actual=hashlib.sha256(raw).hexdigest(),soul=hashlib.sha256((slot/pin/'SOUL.md').read_bytes()).hexdigest(),uid=os.geteuid(),private=slot.stat().st_mode&0o077==0)))"
                cold=json.loads(guest('/usr/bin/python3','-IBc',probe,base,org,emp));assert cold['private'] and cold['uid']>0 and cold['target']==rec['approved_target'] and cold['pin']==cold['actual']==pin and cold['soul']==hashlib.sha256(soul.encode()).hexdigest();rec['cold_readback']=cold
                with closing(HTTPConnection('127.0.0.1',http.server_port,timeout=5)) as con:
                    con.request('GET',f'/api/tenants/{org}/employees/{emp}');res=con.getresponse();assert res.status==401 and json.loads(res.read())=={'error':'SIGN_IN'}
                if missing_starter:
                    with s.tx() as db:assert not db.execute('SELECT 1 FROM runtime_starts').fetchone()
                    rec['start_reservations_after_refusal']=0
                rec['status']='PASS'
            finally:stop.set();op.join(30);http.shutdown();server.join();http.server_close()
    except Exception as exc:
        rec['error']=str(exc) if re.fullmatch('[A-Za-z0-9_]{1,80}',str(exc)) else type(exc).__name__
    finally:
        subprocess.run(cmd+['/bin/rm','-rf','--',base],check=True,timeout=15);subprocess.run(cmd+['/usr/bin/test','!','-e',base],check=True,timeout=15)
        rec['cleanup_verified']=not Path(tmp).exists();rec['sources']={p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in ('de-server/tenant/app.js','de-server/tenant/index.html','de-server/tenant/tenant_delivery.py','de-client/distribution/tenant_profile_receiver.py')}
        (out/'receipt.json').write_text(json.dumps(rec,ensure_ascii=False,indent=2)+'\n',encoding='utf8');print((out/'receipt.json').relative_to(ROOT),rec['status'],rec.get('error',''));return 0 if rec['status']=='PASS' and rec['cleanup_verified'] else 2
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--user',required=True);p.add_argument('--missing-starter',action='store_true');p.add_argument('--missing-pair',action='store_true');args=p.parse_args();raise SystemExit(main(args.user,args.missing_starter,args.missing_pair))
