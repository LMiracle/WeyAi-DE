"""Optional release operator gate. The supervisor owns the isolated lane and its probe/readback adapter.
Do not expose a path, executable, user-chosen target or activation switch on the HTTP surface.
"""
import json,os,re,sqlite3,sys
from pathlib import Path
from ledger import canon,key,need,Refused
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'lifecycle'))
import program_trial as trial,rollback_acceptance as recovery

EXE='deepseek-harness-sdk-runtime-linux-x64'
TABLE='CREATE TABLE IF NOT EXISTS offline_trials(org TEXT NOT NULL,employee TEXT NOT NULL,decision TEXT NOT NULL,digest TEXT NOT NULL UNIQUE,body TEXT NOT NULL,approver TEXT,phase TEXT NOT NULL,deployer TEXT,last_proof TEXT,PRIMARY KEY(org,employee,decision))'

class OfflineTrial:
    def __init__(self,control,lane,base_digest,manifest,baseline,adapter,*,recovery_only=False):
        self.control=control;self.db=control.ledger;self.lane=Path(lane);self.adapter=adapter
        need(self.lane.is_absolute() and self.lane.resolve(strict=True)==self.lane and self.lane.is_dir(),'TRIAL_PRIVATE_ROOT')
        if os.name=='posix':need(self.lane.stat().st_uid==os.geteuid() and not self.lane.stat().st_mode&0o077,'TRIAL_PRIVATE_ROOT')
        try:
            m=json.loads(canon(manifest));t=m['target'];need(recovery.keys(m,'decision target programs profile memory') and recovery.keys(t,'tenant employee host instance workspace') and all(recovery.ident(x) for x in t.values()) and recovery.ident(m['decision']) and all(recovery.digest(m[k]) for k in ('profile','memory')),'TRIAL_MANIFEST');self.slots=trial.Slots(self.lane,m['programs'])
            need(recovery.keys(baseline,'session message log file bytes row') and recovery.digest(baseline['file']) and recovery.digest(baseline['log']) and recovery.ident(baseline['row']) and recovery.ident(baseline['message']) and type(baseline['bytes']) is int and 0<baseline['bytes']<=1048576 and re.fullmatch('de-[0-9a-f]{24}',baseline['session']),'TRIAL_BASELINE')
        except (KeyError,TypeError,ValueError) as e:raise Refused('TRIAL_REGISTRATION') from e
        self.args=(t['tenant'],t['employee'],m['decision']);self.base=base_digest;body=control.source();need(key(body)==base_digest and body.get('format')=='de-release/1' and all(body['target'].get(k)==t[k] for k in ('tenant','employee','host','instance')),'TRIAL_BASE_RELEASE');self.binding=body['binding'];prev=m['programs']['previous'];need(prev==dict(version=body['cli_version'],sha256=body['runtime_files'].get(EXE)),'TRIAL_BASE_PROGRAM');need(self.binding==control.target.identity(),'HOST_BINDING');need(callable(adapter.probe) and callable(adapter.readback),'TRIAL_OBSERVER');lane_stat=self.lane.stat();self.body=dict(format='de-release-offline-trial/1',lane_pin=key([str(self.lane),lane_stat.st_dev,lane_stat.st_ino]),base_release=base_digest,binding=self.binding,manifest=m,baseline=json.loads(canon(baseline)),activation_allowed=False);observer_pin=getattr(adapter,'registration_pin',None)
        if observer_pin is not None:need(recovery.digest(observer_pin),'TRIAL_OBSERVER');self.body['observer_pin']=observer_pin
        self.recovery_only=recovery_only
        if recovery_only:
            with self.db.tx(False) as c:
                self._base(c);row=c.execute('SELECT digest,body,phase,approver,deployer FROM offline_trials WHERE org=? AND employee=? AND decision=?',self.args).fetchone()
                need(row and row['phase'] in ('pending_reconcile','unknown','target_scope_changed') and row['approver'] and row['deployer'],'NOT_DISPATCHED')
                old=json.loads(row['body']);scope=old.get('retained_scope_sha256');need(recovery.digest(scope) and observer_pin is not None,'TRIAL_REBIND');self.body['retained_scope_sha256']=scope;self.digest=key(self.body);self._row(c)
            return
        retained=getattr(adapter,'approved_scope',None)
        if retained is not None:need(recovery.digest(retained),'RETAINED_SCOPE_UNCONFIRMED');self.body['retained_scope_sha256']=retained
        self.digest=key(self.body)
        with self.db.tx() as c:
            c.execute(TABLE);self._base(c);old=c.execute('SELECT digest FROM offline_trials WHERE org=? AND employee=? AND decision=?',self.args).fetchone()
            if old:need(old[0]==self.digest,'TRIAL_REBIND')
            else:
                need(not c.execute("SELECT 1 FROM offline_trials WHERE org=? AND employee=? AND phase NOT IN ('verified_offline_rollback','candidate_probe_only','fallback_failed','scope_changed','target_scope_changed')",self.args[:2]).fetchone(),'UNRESOLVED_TRIAL');c.execute('INSERT INTO offline_trials VALUES(?,?,?,?,?,NULL,?,NULL,NULL)',(*self.args,self.digest,canon(self.body),'preview'));self.db.log(c,self.args[:2],self.digest,'catalog','offline_staged')

    def _base(self,c):
        row=c.execute('SELECT digest,body,phase,facts FROM heads WHERE org=? AND employee=?',self.args[:2]).fetchone();need(row and row['digest']==self.base and row['phase']=='installed_verified','BASE_NOT_INSTALLED');b=json.loads(row['body']);f=json.loads(row['facts']);need(key(b)==self.base and f.get('release')==self.base and f.get('binding')==self.binding and f.get('target')==b['target'] and f.get('runtime_files')==b['runtime_files'] and f.get('cli_version')==b['cli_version'],'BASE_RECEIPT_DRIFT')

        reg=getattr(self.adapter,'r',{})
        if reg.get('format')=='de-local-observer/2':
            proof=reg['install_proof'];head=c.execute('SELECT approver FROM heads WHERE org=? AND employee=?',self.args[:2]).fetchone()
            need(head and key(head[0])==proof['approver_sha256'] and key(f)==proof['receipt_sha256'],'BASE_RECEIPT_DRIFT')

    def _row(self,c):
        self._base(c);r=c.execute('SELECT * FROM offline_trials WHERE org=? AND employee=? AND decision=?',self.args).fetchone();need(r and r['digest']==self.digest and r['body']==canon(self.body),'TRIAL_DRIFT');return r

    def _view(self,r):
        m=self.body['manifest'];return dict(format=self.body['format'],digest=self.digest,base_release=self.base,decision=m['decision'],target=m['target'],programs=m['programs'],profile_sha256=m['profile'],memory_sha256=m['memory'],baseline_sha256=key(self.body['baseline']),phase=r['phase'],approved_by=r['approver'],last_receipt=json.loads(r['last_proof']) if r['last_proof'] else None,activation_allowed=False,im_online=None)

    def _current(self,actor=None):
        ident=self.lane.stat();need(self.lane.resolve(strict=True)==self.lane and key([str(self.lane),ident.st_dev,ident.st_ino])==self.body['lane_pin'],'TRIAL_LANE_DRIFT')
        need(key(self.control.source())==self.base and self.control.target.identity()==self.binding,'HOST_OR_RELEASE_DRIFT')
        if getattr(self.adapter,'r',{}).get('format')=='de-local-observer/2':self.adapter.verify_current_install()
        if 'retained_scope_sha256' in self.body:
            live=self.adapter.read_scope_pin()  # transport refusal is not affirmative evidence of drift
            need(recovery.digest(live),'RETAINED_SCOPE_UNCONFIRMED')
            if live!=self.body['retained_scope_sha256']:
                if actor is not None:
                    # Never terminalize a dispatched or ambiguous operation as 'never dispatched'.
                    with self.db.tx() as c:
                        self._row(c)
                        changed=c.execute("UPDATE offline_trials SET phase='scope_changed' WHERE digest=? AND phase IN ('preview','approved') AND deployer IS NULL AND last_proof IS NULL",(self.digest,)).rowcount
                        if changed:self.db.log(c,self.args[:2],self.digest,actor,'offline_scope_changed')
                raise Refused('RETAINED_SCOPE_CHANGED')

    def _reconcile_refusal(self,p,seen):
        import target_scope_guard as guard
        need(p.role=='deployer','FORBIDDEN');need(seen==self.digest,'STALE')
        with self.db.tx(False) as c:
            r=self._row(c);need(r['deployer'] and r['approver'],'NOT_DISPATCHED');need(p.actor==r['deployer'] and p.actor!=r['approver'],'FORBIDDEN')
            if r['phase']=='target_scope_changed':return self._view(r)
            need(r['phase'] in ('unknown','pending_reconcile'),'REFUSAL_UNCONFIRMED')
        try:
            st=self.lane.stat();need(self.lane.resolve(strict=True)==self.lane and key([str(self.lane),st.st_dev,st.st_ino])==self.body['lane_pin'] and self.control.target.identity()==self.binding and key(self.control.source())==self.base,'REFUSAL_UNCONFIRMED')
            if getattr(self.adapter,'r',{}).get('format')=='de-local-observer/2':self.adapter.verify_current_install()
            sel=self.slots.inspect();role=sel['selected'];prior=sel['observations'];scope=self.body['retained_scope_sha256'];q=dict(format='de-local-scoped-launch/1',action=role,registration=self.body['observer_pin'],decision=self.args[2],scope_sha256=scope)
            need(guard.request_ok(q) and sel['phase'] in ('unknown','testing_'+role,'target_scope_changed') and sel['activation_allowed'] is False and type(prior) is list,'REFUSAL_UNCONFIRMED')
            direct=sel['phase']=='target_scope_changed';entries=prior[:-1] if direct else prior
            if role=='candidate':need(entries==[],'REFUSAL_UNCONFIRMED')
            else:
                need(len(entries)==1,'REFUSAL_UNCONFIRMED');code=entries[0]['exit_code'];need(type(code) is int and 0<code<=255 and canon(entries[0])==canon(dict(self.body['manifest']['programs']['candidate'],slot='candidate',started=True,ready=False,exit_code=code)),'REFUSAL_UNCONFIRMED')
            proof=self.adapter.lookup_refusal(role,scope);need(guard.denial(proof,q) and (not direct or canon(prior[-1])==canon(proof)),'REFUSAL_UNCONFIRMED');evidence=canon(proof)
        except (ValueError,EOFError,OSError,KeyError,IndexError,TypeError,AttributeError,sqlite3.Error):raise Refused('REFUSAL_UNCONFIRMED') from None
        with self.db.tx() as c:
            r=self._row(c);need(r['deployer']==p.actor,'FORBIDDEN')
            if r['phase']=='target_scope_changed':need(r['last_proof']==evidence,'TRIAL_RECEIPT_DRIFT')
            else:
                need(r['phase'] in ('pending_reconcile','unknown') and r['last_proof'] is None,'TRIAL_RECEIPT_DRIFT');c.execute("UPDATE offline_trials SET phase='target_scope_changed',last_proof=? WHERE digest=?",(evidence,seen));self.db.log(c,self.args[:2],seen,p.actor,'offline_refusal_reconciled')
            return self._view(self._row(c))

    def action(self,p,e,op,seen):
        # Never consult a target on a cross-tenant request or mere preview.
        self.db.view(p,e);need((p.org,e)==self.args[:2],'NOT_FOUND');need(op in ('review','approve','deploy','reconcile'),'NOT_FOUND')
        if op=='reconcile':return self._reconcile_refusal(p,seen)
        need(op=='review' or not self.recovery_only,'RECOVERY_ONLY')
        if op=='review':
            with self.db.tx(False) as c:return self._view(self._row(c))
        need(p.role==('publisher' if op=='approve' else 'deployer'),'FORBIDDEN');need(seen==self.digest,'STALE')
        with self.db.tx(False) as c:need(self._row(c)['phase'] not in ('scope_changed','target_scope_changed'),'NEW_DECISION_REQUIRED')
        self._current(p.actor)
        with self.db.tx() as c:
            r=self._row(c);need(r['phase'] not in ('scope_changed','target_scope_changed'),'NEW_DECISION_REQUIRED')
            if op=='approve':
                if not r['approver']:
                    c.execute("UPDATE offline_trials SET approver=?,phase='approved' WHERE digest=? AND phase='preview'",(p.actor,seen));self.db.log(c,self.args[:2],seen,p.actor,'offline_approved')
                return self._view(self._row(c))
            need(r['approver'],'NOT_APPROVED');need(p.actor!=r['approver'],'SEPARATE_ROLES');send=r['phase']=='approved'
            if send:
                c.execute("UPDATE offline_trials SET phase='pending_reconcile',deployer=? WHERE digest=?",(p.actor,seen));self.db.log(c,self.args[:2],seen,p.actor,'offline_trial_reserved')
        try:
            if send:self.slots.prepare();selector=self.slots.exercise(self.adapter.probe)
            else:selector=self.slots.inspect()
            receipt=None;phase={'candidate_ready':'candidate_probe_only','fallback_failed':'fallback_failed','unknown':'unknown'}.get(selector['phase'],'pending_reconcile')
            if selector['phase']=='target_scope_changed':
                import target_scope_guard as guard
                role=selector['selected'];entries=selector['observations'];request=dict(format='de-local-scoped-launch/1',action=role,registration=self.body.get('observer_pin'),decision=self.args[2],scope_sha256=self.body.get('retained_scope_sha256'))
                need(role in ('candidate','previous') and selector['activation_allowed'] is False and len(entries)==(1 if role=='candidate' else 2) and guard.denial(entries[-1],request),'TRIAL_RECEIPT_DRIFT')
                if role=='previous':
                    first=entries[0];code=first.get('exit_code');need(type(code) is int and 1<=code<=255 and canon(first)==canon(dict(self.body['manifest']['programs']['candidate'],slot='candidate',started=True,ready=False,exit_code=code)),'TRIAL_RECEIPT_DRIFT')
                evidence=canon(entries[-1])
                with self.db.tx() as c:
                    r=self._row(c);need(r['phase'] in ('pending_reconcile','target_scope_changed') and r['deployer'] is not None,'TRIAL_RECEIPT_DRIFT')
                    if r['phase']=='pending_reconcile':
                        c.execute("UPDATE offline_trials SET phase='target_scope_changed',last_proof=? WHERE digest=?",(evidence,seen));self.db.log(c,self.args[:2],seen,p.actor,'offline_target_scope_changed')
                    else:need(r['last_proof']==evidence,'TRIAL_RECEIPT_DRIFT')
                raise Refused('TARGET_SCOPE_CHANGED')
            if selector['phase']=='candidate_ready':
                pin=self.body['manifest']['programs']['candidate']
                need(canon(selector)==canon(dict(phase='candidate_ready',selected='candidate',activation_allowed=False,observations=[dict(pin,slot='candidate',started=True,exit_code=0,ready=True)])),'TRIAL_RECEIPT_DRIFT')
            if selector['phase']=='rolled_back':
                items,w=self.adapter.readback(self.args[2]);need(type(items) is list and len(items)==2 and canon(items[0])==canon(self.body['baseline']),'TRIAL_BASELINE_DRIFT');verdict=recovery.assess(self.body['manifest'],items,selector,w);phase=verdict['status'];receipt=dict(**verdict,selected=selector['selected'],cli_version=w['read_by']['version'],evidence_sha256=key([items,selector,w]))
            self._current()
            with self.db.tx() as c:
                r=self._row(c);facts=canon(receipt) if receipt else None
                need(r['phase']!='target_scope_changed','NEW_DECISION_REQUIRED')  # a late unknown read must not undo a reconciled refusal
                if r['phase'] in ('verified_offline_rollback','candidate_probe_only','fallback_failed','unknown'):
                    need(r['phase']==phase and r['last_proof']==facts,'TRIAL_RECEIPT_DRIFT')
                elif r['phase']!=phase:
                    c.execute('UPDATE offline_trials SET phase=?,last_proof=? WHERE digest=?',(phase,facts,seen));self.db.log(c,self.args[:2],seen,p.actor,'offline_'+phase)
                return self._view(self._row(c))
        except Refused:raise
        except (OSError,sqlite3.Error,TypeError,KeyError,ValueError,IndexError):raise Refused('TRIAL_UNCONFIRMED') from None
