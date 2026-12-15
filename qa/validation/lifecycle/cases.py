"""Independent, subprocess-only acceptance of the bounded local lifecycle CLI (Linux)."""
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

CLI = Path('/product/lifecycle.py')
T05 = Path('/approved.sqlite')
DB_SHA = 'd5ad3e64663c032a26111264f9ccbb69fd3ab945339b8ca30276423f97224f44'

def enc(x):
    return json.dumps(x, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()

def sha(b):
    return hashlib.sha256(b).hexdigest()

def jsdigest(x):
    return sha(json.dumps(x, ensure_ascii=False, separators=(',', ':')).encode())

def epoch():
    return time.time_ns() // 1000000

def event(case, **kw):
    print(json.dumps(dict(case=case, **kw), ensure_ascii=False, sort_keys=True), flush=True)

def run(args, data=None):
    return subprocess.run(args, input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=8)

def testkey(d, name):
    k = d / (name + '.pem')
    subprocess.run(['/usr/bin/openssl','genpkey','-algorithm','Ed25519','-out',str(k)], check=True)
    p = run(['/usr/bin/openssl','pkey','-in',str(k),'-pubout','-outform','DER'])
    assert p.returncode == 0 and p.stdout[:-32].hex() == '302a300506032b6570032100'
    return p.stdout[-32:].hex()

class Cases(unittest.TestCase):
    def setUp(self):
        self.assertTrue(CLI.is_file(), 'ENTRYPOINT_MISSING: no local signed release/lease consumer')
        self.tmp = tempfile.TemporaryDirectory(dir='/work'); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name); self.keys = self.root/'keys'; self.keys.mkdir()
        self.trust = {name: testkey(self.keys,name) for name in ('lease','release')}
        self.auth = self.root/'authority'; self.seat = self.root/'seat'
        self.assertEqual(sha(T05.read_bytes()), DB_SHA)
        with sqlite3.connect('file:/approved.sqlite?immutable=1&mode=ro', uri=True) as sql:
            rows = sql.execute('select tenant,employee,revision,approver,snapshot,digest from approved').fetchall()
        self.assertEqual(len(rows), 1)
        tenant, employee, self.rev, self.reviewer, snapshot, self.approval = rows[0]
        self.config = json.loads(snapshot)
        self.assertEqual(self.approval, jsdigest([1,tenant,employee,self.rev,self.config]))
        self.target = dict(tenant=tenant, employee=employee, host=self.config['host'], instance='inst-sales-01', im='fixture-im-sales')
        self.cli('authority-init', self.auth)
        self.enroll(self.seat, self.target)

    def cli(self, *args, inp=None, code=None):
        p = run([sys.executable,'-I','-B',str(CLI),*map(str,args)], enc(inp) if inp is not None else b'')
        self.assertEqual(p.returncode, 0 if code is None else 2, (args[0],p.stdout[:300],p.stderr[:300]))
        obj = json.loads(p.stdout)
        if code: self.assertEqual(obj['error'],code)
        return obj

    def enroll(self, seat, target):
        self.cli('enroll',seat,inp=dict(target=target,keys=self.trust))

    def lease(self,t=None,ttl=30000,code=None):
        return self.cli('issue',self.auth,self.keys,ttl,inp=t or self.target,code=code)

    def package(self, lease, seq=1, version='1.0.0', schema=1, **changes):
        target=lease['body']['target']; cfg=dict(self.config,employee=target['employee'],host=target['host'])
        cfg=dict(sorted(cfg.items())); approval=jsdigest([1,target['tenant'],target['employee'],self.rev,cfg])
        body=dict(type='de-profile-release/1',target=target,generation=lease['body']['generation'],sequence=seq,
                  config_revision=self.rev,config_approval=approval,config=cfg,
                  profile=dict(version=version,data_schema=schema)); body.update(changes)
        return self.cli('seal', self.keys, sha(enc(body)), inp=body)

    def apply(self,seat,lease,package,code=None):
        return self.cli('activate',seat,inp=dict(lease=lease,release=package),code=code)

    def check(self, seat=None,code=None):
        return self.cli('check',seat or self.seat,code=code)

    def test_A02_target_bytes_and_approval(self):
        l=self.lease(); p=self.package(l); self.assertEqual(p['body']['config_approval'],self.approval)
        for k in self.target:
            s=self.root/('wrong-'+k); self.enroll(s,dict(self.target,**{k:'different-id'}))
            self.apply(s,l,p,'BINDING'); self.check(s,'INACTIVE')
        for which in ('lease','release'):
            bad=json.loads(json.dumps(l if which=='lease' else p));bad['signature']='0'*128
            self.apply(self.seat,bad if which=='lease' else l,bad if which=='release' else p,'SIGNATURE')
        changed=json.loads(json.dumps(p)); changed['body']['config']['rules']+='!'
        self.apply(self.seat,l,changed,'SIGNATURE'); self.check(code='INACTIVE')
        self.cli('seal', self.keys, '0'*64, inp=p['body'], code='APPROVAL_DIGEST')
        extra=dict(p['body'], plugin='anything'); self.cli('seal',self.keys,sha(enc(extra)),inp=extra,code='FORMAT')
        bad=dict(p['body'],config_approval='0'*64);self.cli('seal',self.keys,sha(enc(bad)),inp=bad,code='CONFIG_APPROVAL')
        r=self.apply(self.seat,l,p); r2=self.check(); self.assertEqual(r2['release_sha256'],sha(enc(p['body'])))
        self.assertEqual(r2['config_approval'],self.approval); self.assertEqual(r2['target'],self.target)
        with sqlite3.connect('file:'+str(self.seat/'anchor.sqlite')+'?mode=ro',uri=True) as db:
            pair,actual_digest=db.execute('select pair,digest from seat').fetchone()
        stored=json.loads(pair)['release']['body'];self.assertEqual(stored['config'],self.config); self.assertEqual(actual_digest,sha(enc(stored)))
        self.assertEqual(self.apply(self.seat,l,p)['release_sha256'],r['release_sha256'])
        event('A-02',source='T05 browser-approved SQLite row',reviewer=self.reviewer,rev=self.rev,approved=self.approval,
              loaded=r2,negative_fields=list(self.target),im_roundtrip='NOT_RUN')

    def test_A06_no_authority_until_expiry(self):
        l=self.lease(ttl=2100);p=self.package(l);self.apply(self.seat,l,p)
        self.auth.rename(self.root/'authority-unavailable'); self.keys.rename(self.root/'keys-unavailable')
        first=self.check(); second=self.check(); deadline=l['body']['expires_ms']
        self.assertLess(second['checked_ms'], deadline); self.assertEqual(first['release_sha256'],second['release_sha256'])
        time.sleep(max(0,(deadline-epoch())/1000)+0.035)
        no=self.check(code='EXPIRED');self.assertGreaterEqual(no['checked_ms'],deadline)
        self.apply(self.seat,l,p,'EXPIRED')
        event('A-06',issued_ms=l['body']['starts_ms'],allowed_ms=[first['checked_ms'],second['checked_ms']],expires_ms=deadline,
              denied_ms=no['checked_ms'],im_model='NOT_RUN',mechanism='separate signer and registry paths unavailable; local gate only')

    def test_A07_revoke_replay_other_employee_and_handoff(self):
        other=dict(self.target,employee='A-finance',instance='inst-finance-01',im='fixture-im-finance')
        f=self.root/'finance'; self.enroll(f,other); fl=self.lease(other); fp=self.package(fl);self.apply(f,fl,fp)
        l=self.lease(ttl=3300);p=self.package(l);self.apply(self.seat,l,p)
        client=self.root/'old-client';client.mkdir();backup=self.root/'old-client-backup'
        wire=enc(dict(lease=l,release=p));(client/'cached-pair.json').write_bytes(wire);(client/'memory').write_text('historical-marker')
        shutil.copytree(client,backup); (client/'cached-pair.json').unlink(); (client/'memory').unlink()
        new=dict(self.target,host='host-two',instance='inst-sales-02'); ns=self.root/'new';self.enroll(ns,new)
        self.lease(new,code='LEASE_OUTSTANDING'); deadline=l['body']['expires_ms']
        deny=self.cli('revoke',self.auth,self.keys,l['body']['generation'],inp=self.target); self.cli('retire',f,inp=deny,code='BINDING')
        self.cli('retire',self.seat,inp=deny); self.check(code='REVOKED')
        shutil.copytree(backup,client,dirs_exist_ok=True); restored=(client/'cached-pair.json').read_bytes()
        self.assertEqual(sha(restored),sha(wire)); self.assertEqual((client/'memory').read_text(),'historical-marker')
        self.cli('activate',self.seat,inp=json.loads(restored),code='REVOKED')
        with sqlite3.connect('file:'+str(self.seat/'anchor.sqlite')+'?mode=ro',uri=True) as db:
            gen,floor=db.execute('select generation,retired from seat').fetchone(); self.assertEqual((gen,floor),(1,1))
        self.lease(new,code='LEASE_OUTSTANDING'); self.assertEqual(self.check(f)['release_sha256'], sha(enc(fp['body'])))
        time.sleep(max(0,(deadline-epoch())/1000)+0.03); n=self.lease(new); np=self.package(n); result=self.apply(ns,n,np)
        self.assertGreaterEqual(n['body']['starts_ms'],deadline);self.assertGreater(n['body']['generation'],l['body']['generation'])
        self.check(code='REVOKED');self.apply(ns,l,p,'BINDING'); self.check(f)
        event('A-07',old_generation=l['body']['generation'],old_expires_ms=deadline,new_starts_ms=n['body']['starts_ms'],new_target=result['target'],
              new_generation=result['generation'],revocation='delivered locally',old_disk_backup_sha256=sha(restored),retired_floor_sql=floor,
              restored_old_pair='REVOKED',unaffected=self.check(f)['target'],im_disconnect='NOT_RUN')

    def test_A07_offline_without_delivery(self):
        l=self.lease(ttl=1900);p=self.package(l);self.apply(self.seat,l,p)
        new=dict(self.target,host='host-two',instance='offline-next');ns=self.root/'new';self.enroll(ns,new)
        self.cli('revoke',self.auth,self.keys,l['body']['generation'],inp=self.target) # notice deliberately NOT delivered
        self.lease(new,code='LEASE_OUTSTANDING'); self.check()
        time.sleep(max(0,(l['body']['expires_ms']-epoch())/1000)+0.03); no=self.check(code='EXPIRED')
        n=self.lease(new);self.apply(ns,n,self.package(n)); self.apply(self.seat,l,p,'EXPIRED')
        self.assertGreaterEqual(n['body']['starts_ms'],l['body']['expires_ms'])
        event('A-07-offline',expires_ms=l['body']['expires_ms'],denied_ms=no['checked_ms'],new_starts_ms=n['body']['starts_ms'],old_backup='EXPIRED')

    def test_concurrent_lease_and_state_fail_closed(self):
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(lambda _:run([sys.executable,'-I','-B',str(CLI),'issue',str(self.auth),str(self.keys),'30000'],enc(self.target)),range(2)))
        self.assertEqual(sorted(r.returncode for r in results),[0,2]); l=json.loads(next(r.stdout for r in results if not r.returncode))
        self.assertEqual(json.loads(next(r.stdout for r in results if r.returncode))['error'],'LEASE_OUTSTANDING')
        p=self.package(l);self.apply(self.seat,l,p);self.apply(self.seat,l,self.package(l,1,'9.0.0'),'RELEASE_CONFLICT')
        self.cli('revoke',self.auth,self.keys,l['body']['generation']+1,inp=self.target,code='BINDING')
        counterfeit=self.root/'counterfeit';counterfeit.mkdir();testkey(counterfeit,'lease');other=self.root/'other-authority';self.cli('authority-init',other)
        untrusted=self.cli('issue',other,counterfeit,30000,inp=self.target);self.apply(self.seat,untrusted,p,'SIGNATURE')
        self.assertEqual(self.check()['release_sha256'],sha(enc(p['body'])))
        self.cli('enroll',self.seat,inp=dict(target=self.target,keys=self.trust),code='ALREADY_EXISTS')
        with sqlite3.connect(self.seat/'anchor.sqlite') as db:
            db.execute('update clock set floor_ms=? where id=1',(epoch()+100000,))  # simulate stored future high-water, never change system time
        self.check(code='CLOCK_ROLLBACK')
        (self.seat/'anchor.sqlite').rename(self.root/'unavailable-anchor');self.cli('activate',self.seat,inp=dict(lease=l,release=p),code='STATE_UNAVAILABLE');self.check(code='STATE_UNAVAILABLE')
        event('guardrails',concurrent_issuance=['issued','LEASE_OUTSTANDING'],conflict='RELEASE_CONFLICT',missing_anchor='STATE_UNAVAILABLE',wrong_signer='SIGNATURE')

    def test_A08_profile_restart_upgrade_reject_and_rollback(self):
        data=self.root/'client-data';data.mkdir(); l=self.lease();p=self.package(l); self.apply(self.seat,l,p)
        def add(folder, n):
            (folder/'memory').open('ab').close()
            with (folder/'memory').open('ab') as f:f.write(('MEMORY-'+str(n)+'\n').encode())
            with sqlite3.connect(folder/'sessions.db') as db:
                db.execute('create table if not exists history(id integer primary key, text text not null)');db.execute('insert into history values (?,?)',(n,'HISTORY-DATA-'+str(n)))
            (folder/('attach-'+str(n))).write_bytes(bytes([0,255,n]))
        def view(folder):
            with sqlite3.connect('file:'+str(folder/'sessions.db')+'?mode=ro',uri=True) as db:
                return dict(memory=(folder/'memory').read_text(),history=db.execute('select id,text from history order by id').fetchall(),
                            attachments={f.name:sha(f.read_bytes()) for f in sorted(folder.glob('attach-*'))})
        versions=[]
        def version():
            loaded=self.check()['profile']['version'];versions.append(loaded);return loaded
        add(data,1); before=view(data); self.assertEqual(version(),'1.0.0')
        backup=self.root/'data-only-backup';shutil.copytree(data,backup);self.assertEqual(view(backup),before)
        self.apply(self.seat,l,self.package(l,2,'2.0.0'));self.assertEqual(version(),'2.0.0');self.assertEqual(view(data),before)
        add(data,2); after=view(data);self.assertEqual(len(after['history']),2);self.assertEqual(len(after['attachments']),2)
        bad=self.package(l,3,'3.0.0',schema=2);self.apply(self.seat,l,bad,'DATA_INCOMPATIBLE'); self.assertEqual(version(),'2.0.0'); self.assertEqual(view(data),after)
        self.apply(self.seat,l,p,'STALE_RELEASE');new=self.package(l,4,'1.0.0')
        with sqlite3.connect(self.seat/'anchor.sqlite') as db:
            db.execute("CREATE TRIGGER qa_abort BEFORE UPDATE OF pair ON seat BEGIN SELECT RAISE(ABORT,'qa write failure'); END")
        self.apply(self.seat,l,new,'STATE_UNAVAILABLE');self.assertEqual(version(),'2.0.0');self.assertEqual(view(data),after)
        with sqlite3.connect(self.seat/'anchor.sqlite') as db: db.execute('DROP TRIGGER qa_abort')
        self.apply(self.seat,l,new)
        self.assertEqual(version(),'1.0.0');self.assertEqual(view(data),after);self.assertEqual(view(backup),before)
        recovery=self.root/'recovery-isolated';shutil.copytree(backup,recovery); self.assertEqual(view(recovery),before)
        self.assertNotEqual(view(recovery),view(data))  # old snapshot would lose newer bytes; never overlay live data
        event('A-08',readback_versions=versions,before=before,after_rollback=view(data),
              failures=['DATA_INCOMPATIBLE','STATE_UNAVAILABLE: injected SQLite write abort'],snapshot_restore='original data recovered to separate copy only',
              rollback='fresh higher-sequence signed release',data_scope='separate synthetic client files, not DSH',runtime_restart='NOT_RUN')

if __name__ == '__main__':
    os.umask(0o077)
    unittest.main(verbosity=2)
