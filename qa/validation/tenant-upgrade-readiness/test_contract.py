import copy,hashlib,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[3]/'de-server/lifecycle'))
H=lambda x:hashlib.sha256(x.encode()).hexdigest()
class Upgrade(unittest.TestCase):
    def setUp(self):
        import upgrade_acceptance as up
        self.check=up.assess;self.failcode=up.Refused;self.seat=dict(tenant='org',workspace='A',employee='sales',instance='seat-1',host='h',room='dm',computer='pc',profile=H('profile'));old=dict(version='0.2.2-rc.2',sha256=H('old'));new=dict(version='0.2.3-alpha.3',sha256=H('new'));turn=dict(session='de-'+H('session')[:24],message='m1',file=H('file'),bytes=13,log=H('log'));self.man=dict(seat=self.seat,previous=old,candidate=new,memory=H('memory'),turn=turn);self.read=dict(seat=self.seat,previous=old,candidate=new,memory_before=H('memory'),memory_after=H('memory'),turn=turn,source_unchanged=True,replayed_turns=0,old_exit=20,candidate_start=21,candidate_exit=30,image=[12,34]);self.online=dict(seat=self.seat,image=[12,34],candidate=new,live_ns=31,heartbeat_200=1,seen_before=133,seen_after=134,socket_verified=True,origin='new-origin',reply='new-reply',member_quote='new-origin',sql_quote='new-origin',model_calls=1)
    def reject(self):self.assertRaises(self.failcode,self.check,self.man,self.read,self.online)
    def test_readiness_without_online_is_not_online(self):self.assertIsNone(self.check(self.man,self.read,None)['im_online'])
    def test_same_candidate_fresh_device_and_quote(self):self.assertTrue(self.check(self.man,self.read,self.online)['im_online'])
    def test_right_version_wrong_process_image(self):self.online['image']=[12,35];self.reject()
    def test_no_old_new_execution_overlap(self):self.read['candidate_start']=20;self.reject()
    def test_wrong_device_cannot_borrow_heartbeat(self):self.online['seat']=self.seat|{'computer':'another'};self.reject()
    def test_identical_timestamp_or_boolean_count(self):self.online['seen_after']=133;self.reject();self.online['seen_after']=134;self.online['heartbeat_200']=True;self.reject()
    def test_content_and_memory_not_just_record_ids(self):self.read['turn']=self.man['turn']|{'file':H('other')};self.reject();self.read['turn']=self.man['turn'];self.read['memory_after']=H('changed');self.reject()
    def test_recovery_is_not_a_new_turn(self):self.read['replayed_turns']=1;self.reject()
    def test_reply_must_quote_new_origin_in_both_reads(self):self.online['sql_quote']='other';self.reject();self.online.update(sql_quote='new-origin',origin='m1',member_quote='m1');self.reject()
if __name__=='__main__':unittest.main()
