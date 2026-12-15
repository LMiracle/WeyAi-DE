import hashlib,json,subprocess,sys,unittest,sqlite3
from contextlib import closing
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];sys.path.insert(0,str(HERE.parent/'tenant-profile'));import test_onboarding as fx

def seed(f):
    s=f.s;s.resource('alpha','group','desk','业务群');s.save('admin','alpha','emp',1,f.profile|dict(groups=['desk']));s.save('admin','alpha','fin',0,f.profile|dict(name='同名员工',groups=['desk']));s.save('admin','alpha','off',0,f.profile);s.provision('beta','另一企业','workspace-b','other');
    for kind,key in [('host','target'),('owner','owner'),('group','desk')]:s.resource('beta',kind,key,'乙资源')
    for emp in ['emp','fin','foreign']:s.save('other','beta',emp,0,f.profile|dict(groups=['desk']))
    return dict(mode='mentions_and_aliases',employees=[dict(id='emp',aliases=['销售','运营']),dict(id='fin',aliases=['财务','运营'])],contactId='emp')

class Routing(unittest.TestCase):
    def setUp(self):
        self.f=f=fx.SingleSession('test_unregistered_has_no_install_or_start');f.setUp();self.addCleanup(f.doCleanups);self.data=seed(f);self.path='/api/tenants/alpha/group-routing/desk'
    def save(self,rev=0,data=None):return self.f.req(self.path,dict(revision=rev,policy=self.data if data is None else data))
    def freeze(self,rev=1):return self.f.req(self.path+'/freeze',dict(revision=rev))
    def test_cas_freeze_bytes_and_latest_pin_survive_cold_open(self):
        f=self.f;self.assertEqual(self.save(),(200,{'revision':1}));self.assertEqual(self.save(1),(200,{'revision':1}));self.assertEqual(self.save(0)[0],409);code,v=self.freeze();self.assertEqual(code,200);self.assertEqual(self.freeze(),(200,v));self.assertEqual(f.req(self.path)[1]['frozen'],v);s,snapshot=f.req(self.path+'/frozen/'+v['digest']);self.assertEqual(s,200);self.assertEqual((snapshot['tenant'],snapshot['config']['orgId'],snapshot['config']['contactId']),('alpha','team','emp'))
        with closing(sqlite3.connect(f.s.path.as_uri()+'?mode=ro',uri=True)) as db:
            raw,actor=db.execute('SELECT body,actor FROM group_route_versions').fetchone();self.assertEqual((json.loads(raw),actor),(snapshot,'admin'));self.assertEqual(hashlib.sha256(raw.encode()).hexdigest(),v['digest'])
        self.assertEqual(self.save(1,self.data|dict(contactId=None))[0],200);self.assertEqual(self.freeze(1)[0],409);self.assertEqual(f.req(self.path+'/frozen/'+v['digest'])[0],200);v2=self.freeze(2)[1];self.assertNotEqual(v['digest'],v2['digest']);self.assertEqual(f.req(self.path+'/frozen/'+v['digest'])[0],409);self.assertEqual(f.p.ops,[])
    def test_group_scope_role_and_uneligible_employee_denials(self):
        f=self.f;s,v=f.req(self.path);self.assertEqual(s,200);self.assertEqual({r['id'] for r in v['eligible']},{'emp','fin'});self.assertEqual(f.req(self.path.replace('alpha','beta'))[0],404);self.assertEqual(f.req(self.path.replace('desk','other'))[0],404)
        for emp in ('off','foreign'):
            self.assertEqual(self.save(data=self.data|dict(employees=[{'id':emp,'aliases':[]}],contactId=emp))[0],409)
        self.assertEqual(self.save()[0],200);pin=self.freeze()[1]['digest'];f.s.grant('alpha','admin','viewer');self.assertEqual(f.req(self.path)[0],403);self.assertEqual(self.save(1)[0],403);self.assertEqual(self.freeze()[0],403);self.assertEqual(f.req(self.path+'/frozen/'+pin)[0],403)
        f.s.grant('beta','admin','admin');self.assertEqual(f.req(self.path.replace('alpha','beta'))[1]['revision'],0)
    def test_missing_contact_duplicate_rows_and_malformed_aliases_rejected(self):
        for patch in [dict(contactId=['emp','fin']),dict(contactId='owner'),dict(employees=[self.data['employees'][0]]*2),dict(employees=[{'id':'emp','aliases':['销售','销售']}]),dict(employees=[{'id':'emp','aliases':['@fin']}]),dict(mode='all'),dict(orgId='foreign')]:
            self.assertEqual(self.save(data=self.data|patch)[0],400)
        self.assertEqual(self.save(data=self.data|dict(employees=[{'id':'emp','aliases':['𠀀'*25]}]))[0],400)
        self.assertEqual(self.f.req(self.path)[1]['revision'],0)
    def test_group_disabled_employee_departure_or_tampering_cannot_publish(self):
        f=self.f;self.assertEqual(self.save()[0],200);pin=self.freeze()[1]['digest'];f.s.save('admin','alpha','fin',1,f.profile);self.assertEqual(self.freeze()[0],409);self.assertEqual(f.req(self.path+'/frozen/'+pin)[0],409);f.s.save('admin','alpha','fin',2,f.profile|dict(groups=['desk']));
        with f.s.tx(True) as db:db.execute("INSERT INTO departures VALUES('alpha','fin','{}','test','admin','pending_reconcile','{}')")
        self.assertEqual(f.req(self.path+'/frozen/'+pin)[0],409);self.assertEqual(self.freeze()[0],409)
        with f.s.tx(True) as db:db.execute("DELETE FROM departures WHERE org='alpha' AND employee='fin'");db.execute("UPDATE group_route_versions SET body='{}'")
        self.assertEqual(f.req(self.path+'/frozen/'+pin)[0],409);self.assertEqual(self.freeze()[0],409);f.s.resource('alpha','group','desk','停用',False);self.assertEqual(f.req(self.path)[0],404)
    def test_actual_frozen_bytes_drive_existing_node_decision(self):
        f=self.f;self.assertEqual(self.save()[0],200)
        for rev,variant in enumerate(('shared','no-contact','mention-only'),1):
            if rev>1:self.assertEqual(self.save(rev-1,self.data|dict(contactId=None if rev==2 else 'emp',mode='mentions_only' if rev==3 else 'mentions_and_aliases'))[0],200)
            pin=self.freeze(rev)[1]['digest'];url=self.path+'/frozen/'+pin
            from http.client import HTTPConnection
            with closing(HTTPConnection('127.0.0.1',f.srv.server_port)) as c:c.request('GET',url,headers={'Cookie':f.cookie});r=c.getresponse();raw=r.read();self.assertEqual(r.status,200)
            self.assertEqual(hashlib.sha256(raw).hexdigest(),pin);res=subprocess.run(['node',str(HERE/'decisions.mjs'),pin,str(rev),variant],input=raw,capture_output=True,timeout=8);self.assertEqual(res.returncode,0,res.stderr.decode(errors='replace'));self.assertEqual(json.loads(res.stdout)['ok'],True)
        self.assertFalse(f.p.ops)
if __name__=='__main__':unittest.main()
