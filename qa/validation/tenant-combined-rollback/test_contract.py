from hashlib import sha256
from pathlib import Path
import copy,json,sys,unittest
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT/'de-server/lifecycle'));import rollback_acceptance as r
H=lambda s:sha256(s.encode()).hexdigest()
class Decision(unittest.TestCase):
    def setUp(self):
        t=dict(tenant='a',workspace='w',employee='agent',host='host',instance='i');ps={k:dict(version=v,sha256=H(k)) for k,v in [('candidate','0.2.3-alpha.3'),('previous','0.2.2-rc.2')]};self.m=dict(decision='decision-abc',target=t,programs=ps,profile=H('profile'),memory=H('memory'));self.items=[dict(session='de-'+H(str(i))[:24],message='m-'+str(i),log=H('log'+str(i)),file=H('file'+str(i)),bytes=i,row='row-'+str(i)) for i in (1,2)];self.w=dict(decision=self.m['decision'],target=t,profile=H('profile'),memory=H('memory'),items=copy.deepcopy(self.items),read_by=ps['previous'],business_ids=[x['row'] for x in self.items],check='REVOKED',authority_retired=1,seat_retired=1,new_model_calls=0);self.sel=dict(phase='rolled_back',selected='previous',activation_allowed=False,observations=[ps[k]|dict(slot=k,started=True,ready=(k=='previous'),exit_code=0 if k=='previous' else 1) for k in ('candidate','previous')])
    def go(self):return r.assess(self.m,self.items,self.sel,self.w)
    def refused(self):
        with self.assertRaises(r.Refused):self.go()
    def test_exact_does_not_activate(self):self.assertEqual(self.go(),dict(status='verified_offline_rollback',decision='decision-abc',retained=2,activation_allowed=False))
    def test_program_only_not_accepted(self):self.w['items']=[];self.refused()
    def test_wrong_issuer_or_slot(self):self.w['decision']='other';self.refused();self.w['decision']=self.m['decision'];self.w['read_by']=self.m['programs']['candidate'];self.refused()
    def test_wrong_seat_or_memory(self):self.w['target']=self.m['target']|dict(instance='other');self.refused();self.w['target']=self.m['target'];self.w['memory']=H('wrong');self.refused()
    def test_duplicate_assets_not_two_retained(self):self.items[1]=self.items[0];self.w['items']=self.items;self.refused()
    def test_new_row_or_file_disappears(self):self.w['business_ids'].pop();self.refused();self.w['business_ids'].append('row-2');self.w['items'][1]['file']=H('old');self.refused()
    def test_stale_authority_not_promoted(self):self.w['check']='active';self.refused();self.w['check']='REVOKED';self.w['seat_retired']=False;self.refused()
    def test_unverified_exit_or_new_call(self):self.sel['observations'][0]['exit_code']=None;self.refused();self.sel['observations'][0]['exit_code']=1;self.w['new_model_calls']=1;self.refused()
if __name__=='__main__':unittest.main()
