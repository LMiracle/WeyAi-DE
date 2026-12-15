"""Tenant employee drafts -> immutable onboarding configuration (not an installation receipt)."""
import io,json,zipfile
from store import Store, Problem, need, text, ident, FIELDS, canon, digest

class Employees(Store):
    # The enabled directory remains the only source for *new* selections.
    # A saved draft may retain an old reference without granting it any authority.
    RESOURCE_FIELDS=(('owner','owner',True),('host','host',True),('group','groups',False),
                     ('skill','skills',False),('plugin','plugins',False))

    @classmethod
    def unavailable_resources(cls,db,org,p):
        unavailable=[]
        for kind,field,single in cls.RESOURCE_FIELDS:
            vals=[p[field]] if single else p[field]
            need(type(vals) is list and len(vals)<=32,400,'INVALID_RESOURCE')
            for value in vals:ident(value)
            need(len(set(vals))==len(vals),400,'INVALID_RESOURCE')
            if not vals:continue
            marks=','.join('?' for _ in vals)
            found={r['id']:r for r in db.execute('SELECT id,name,enabled FROM directory WHERE org=? AND kind=? AND id IN ('+marks+')',(org,kind,*vals))}
            for value in vals:
                r=found.get(value)
                if r is None or not r['enabled']:
                    unavailable.append(dict(field=field,id=value,name=r['name'] if r else None,state='disabled' if r else 'missing'))
        return unavailable

    @classmethod
    def validate(cls,db,org,p,*,retained_from=None):
        need(type(p) is dict and set(p)==FIELDS,400,'INVALID_PROFILE');text(p['name'],80,True)
        for k in ('soul','agent','memory','rules'):text(p[k],8192)
        for item in cls.unavailable_resources(db,org,p):
            field,value=item['field'],item['id']
            old=retained_from.get(field) if retained_from is not None else None
            need((value in old if type(old) is list else value==old),409,'RESOURCE_UNAVAILABLE')

    @staticmethod
    def row(db,org,employee):
        r=db.execute('SELECT rev,profile FROM employees WHERE org=? AND id=?',(org,ident(employee))).fetchone();need(r is not None,404,'NOT_FOUND');return r

    @staticmethod
    def freeze_review(db,tenant,employee,revision,profile):
        """Read the most recent *earlier frozen* config for this seat in the caller's transaction."""
        base=db.execute('SELECT rev,sha,body FROM candidates WHERE org=? AND id=? AND rev<? ORDER BY rev DESC LIMIT 1',
                        (tenant['org'],employee,revision)).fetchone()
        result=dict(revision=revision,base=None,changes=[])
        if base is None:return result
        need(digest(base['body'].encode())==base['sha'],409,'CANDIDATE_CHANGED')
        try:
            old=json.loads(base['body']);previous=old['profile']
            expected=dict(format='de-onboarding-config/1',tenant=tenant['org'],workspace=tenant['workspace'],
                          employee=employee,revision=base['rev'],profile=previous)
            need(canon(expected)==base['body'] and type(previous) is dict and previous.keys()==FIELDS,409,'CANDIDATE_CHANGED')
        except (KeyError,TypeError,json.JSONDecodeError):raise Problem(409,'CANDIDATE_CHANGED') from None
        result['base']=dict(revision=base['rev'],digest=base['sha'])
        # Compare exact frozen values; keep order in resource lists because the package digest does.
        for field in ('owner','host','rules','groups','skills','plugins','name','soul','agent','memory'):
            if previous[field]!=profile[field]:result['changes'].append(dict(field=field,before=previous[field],after=profile[field]))
        return result

    @staticmethod
    def group_status(detail,delivery):
        """Describe saved choices; a signed config readback covers files, not group work."""
        revision=detail['revision'];pin=detail['digest'];profile=detail['profile']
        phase='draft' if pin is None else 'frozen'
        facts=delivery.get('observed') or {};target=facts.get('target') or {}
        if (pin and delivery['record_state']=='confirmed' and delivery['state']=='config_installed'
                and facts.get('revision')==revision and facts.get('config_sha256')==pin
                and target.get('tenant')==detail['tenant'] and target.get('employee')==detail['employee']):
            # Detail and delivery are separate scoped reads. Never attach another snapshot's receipt.
            cfg=dict(format='de-onboarding-config/1',tenant=detail['tenant'],workspace=target['workspace'],
                     employee=detail['employee'],revision=revision,profile=profile)
            if digest(canon(cfg).encode())==pin:phase='installation_confirmed'
        unavailable={i['id']:i['state'] for i in detail['unavailable_resources'] if i['field']=='groups'}
        # The current tenant worker has no per-group receipt producer. Never infer this
        # field from directory enrollment, signed files, DM presence, or a QA transcript.
        return dict(revision=revision,configuration=phase,groups=[
            dict(id=g,directory_state=unavailable.get(g,'enabled'),work_state='unverified') for g in profile['groups']])

    def detail(self,actor,org,employee):
        with self.tx() as db:
            tenant=self.scope(db,actor,org);r=self.row(db,org,employee)
            candidate=db.execute('SELECT sha FROM candidates WHERE org=? AND id=? AND rev=?',(org,employee,r['rev'])).fetchone()
            profile=json.loads(r['profile']);out=dict(employee=employee,tenant=org,revision=r['rev'],profile=profile,digest=candidate['sha'] if candidate else None)
            out['unavailable_resources']=self.unavailable_resources(db,org,profile)
            if tenant['role']=='admin':out['freeze_review']=self.freeze_review(db,tenant,employee,r['rev'],profile)
            return out

    @classmethod
    def check_removals(cls,db,org,previous,profile,ack):
        # An older editor may omit options that disappeared from its catalog. Omission
        # alone must not revoke a stored reference, even if directory state just changed.
        wanted=set()
        if previous:
            for item in cls.unavailable_resources(db,org,previous):
                field,value=item['field'],item['id'];selection=profile[field]
                if not (value in selection if type(selection) is list else value==selection):wanted.add((field,value))
        need(type(ack) is list and len(ack)<=98,400,'INVALID_BODY');seen=set()
        for item in ack:
            need(type(item) is dict and set(item)=={'field','id'} and type(item['field']) is str and
                 item['field'] in ('owner','host','groups','skills','plugins'),400,'INVALID_BODY')
            pair=(item['field'],ident(item['id']));need(pair not in seen,400,'INVALID_BODY');seen.add(pair)
        need(wanted==seen,409,'RESOURCE_REMOVAL_CHANGED')

    def save(self,actor,org,employee,rev,profile,*,remove_unavailable=()):
        with self.tx(True) as db:
            self.scope(db,actor,org,True);self.active_employee(db,org,employee);ident(employee);need(type(rev) is int and rev>=0,400,'INVALID_REVISION')
            need(not self.docker_pending(db,org,employee),409,'DOCKER_REPLACE_RECONCILE')
            need(not db.execute("SELECT 1 FROM pair_intents WHERE org=? AND employee=? AND state='pending'",(org,employee)).fetchone(),409,'PAIR_RECONCILE_REQUIRED')
            prev=db.execute('SELECT rev,profile FROM employees WHERE org=? AND id=?',(org,employee)).fetchone()
            need((prev['rev'] if prev else 0)==rev,409,'REVISION_CHANGED')
            previous=json.loads(prev['profile']) if prev else None
            self.validate(db,org,profile,retained_from=previous)
            self.check_removals(db,org,previous,profile,[] if remove_unavailable==() else remove_unavailable)
            raw=canon(profile)
            if not prev:db.execute('INSERT INTO employees VALUES(?,?,1,?)',(org,employee,raw))
            elif raw!=prev['profile']:db.execute('UPDATE employees SET rev=rev+1,profile=? WHERE org=? AND id=?',(raw,org,employee))
            return dict(revision=self.row(db,org,employee)['rev'])

    def freeze(self,actor,org,employee,rev):
        with self.tx(True) as db:
            t=self.scope(db,actor,org,True);self.active_employee(db,org,employee);r=self.row(db,org,employee);need(type(rev) is int and rev==r['rev'],409,'REVISION_CHANGED');p=json.loads(r['profile']);self.validate(db,org,p)
            self.freeze_review(db,t,employee,rev,p)
            body=dict(format='de-onboarding-config/1',tenant=org,workspace=t['workspace'],employee=employee,revision=rev,profile=p)
            raw=canon(body);sha=digest(raw.encode());db.execute('INSERT OR IGNORE INTO candidates VALUES(?,?,?,?,?,?)',(org,employee,rev,sha,raw,actor));stored=db.execute('SELECT sha,body FROM candidates WHERE org=? AND id=? AND rev=?',(org,employee,rev)).fetchone();need(tuple(stored)==(sha,raw),409,'CANDIDATE_CHANGED');return dict(revision=rev,digest=sha,state='config_frozen')

    def package(self,actor,org,employee,sha):
        raw=self.candidate(actor,org,employee,sha);body=json.loads(raw);p=body['profile']
        parts={'onboarding-config.json':raw,'SOUL.md':p['soul'].encode(),'AGENT.md':p['agent'].encode(),'MEMORY.md':p['memory'].encode(),'rules.md':p['rules'].encode(),
               'resources.json':canon({k:p[k] for k in ('owner','host','groups','skills','plugins')}).encode()}
        parts['manifest.json']=canon(dict(format='de-config-draft-package/1',tenant=org,workspace=body['workspace'],employee=employee,revision=body['revision'],config_sha256=sha,files={n:digest(b) for n,b in parts.items()})).encode()
        stream=io.BytesIO()
        with zipfile.ZipFile(stream,'w') as archive:
            for n,b in sorted(parts.items()):archive.writestr(zipfile.ZipInfo(n,date_time=(1980,1,1,0,0,0)),b)
        return stream.getvalue()

    def candidate(self,actor,org,employee,sha):
        with self.tx() as db:
            self.scope(db,actor,org,True);r=self.row(db,org,employee);c=db.execute('SELECT body FROM candidates WHERE org=? AND id=? AND rev=? AND sha=?',(org,employee,r['rev'],sha)).fetchone();need(c is not None,404,'NOT_FOUND');raw=c['body'].encode();need(digest(raw)==sha,409,'CANDIDATE_CHANGED');self.validate(db,org,json.loads(r['profile']));return raw
