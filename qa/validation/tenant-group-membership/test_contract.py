import json,sys,unittest
from pathlib import Path
from unittest.mock import Mock
HERE=Path(__file__).resolve().parent; ROOT=HERE.parents[2];sys.path.insert(0,str(ROOT/'de-client/group'));import tenant_membership as m
class Membership(unittest.TestCase):
    def setUp(self):
        self.b=dict(target=dict(tenant='corp',workspace='im-co',employee='sales',instance='slot',host='host'),digest='a'*64,public='b'*64,revision=3,computer='dev',group='room-1',im_base='http://127.0.0.1:48080',device_token='fixture-device');self.read=Mock(return_value={'groups':['room-1','room-2']});self.http=Mock();self.reply=dict(workspace='im-co',employee='sales',computer='dev',group='room-1',assignment='assign-1',member=True);self.responses=[ [{'id':'sales'}], {'token':'fixture-runtime'},self.reply ];self.http.open.side_effect=self.responses
    def call(self):return m.observe(self.b,self.read,lambda base,workspace:self.http)
    def test_receipt_scoped_to_installed_group_and_runtime_identity(self):
        v=self.call();self.assertEqual(v,dict(format='de-member-observation/1',target=self.b['target'],revision=3,digest='a'*64,computer='dev',group='room-1',assignment='assign-1',membership='confirmed'));self.assertEqual(self.read.call_count,2);self.assertEqual([x.args for x in self.http.open.call_args_list],[('/api/computers/me/agents','fixture-device'),('/api/agents/sales/runtime-token','fixture-device',{}),('/runtime/de-group-membership/room-1','fixture-runtime')]);self.assertNotIn('fixture-',json.dumps(v))
    def test_unconfigured_group_or_invalid_boot_refused_before_network(self):
        for field,value in [('group','other'),('group','../other'),('revision',True),('digest','bad'),('target',dict(self.b['target'],employee='--as'))]:
            with self.subTest(field=field),self.assertRaises(ValueError):m.observe(dict(self.b,**{field:value}),self.read,lambda *args:self.fail('network before validation'))
    def test_ambiguous_or_other_device_assignment_stops_before_token(self):
        for rows in ([{'id':'other'}],[{'id':'sales'},{'id':'sibling'}]):
            self.http.reset_mock();self.http.open.side_effect=[rows]
            with self.assertRaises(ValueError):self.call()
            self.assertEqual(self.http.open.call_count,1)
    def test_no_broad_fallback_on_missing_route_or_unbound_observation(self):
        for delta in ({'member':1},{'member':False},{'workspace':'corp'},{'group':'room-2'},{'computer':'dev2'},{'employee':'other'},{'members':['sibling']},{'assignment':''}):
            self.http.reset_mock();self.http.open.side_effect=[*self.responses[:2],self.reply|delta]
            with self.assertRaises(ValueError):self.call()
            self.assertEqual(self.http.open.call_count,3)
        self.http.reset_mock();self.http.open.side_effect=[*self.responses[:2],OSError('offline')]
        with self.assertRaises(OSError):self.call()
        self.assertEqual(self.http.open.call_count,3)
    def test_changed_install_during_read_cannot_publish(self):
        self.read.side_effect=[{'groups':['room-1']},{'groups':[]}]
        with self.assertRaises(ValueError):self.call()
        self.assertEqual(self.http.open.call_count,3)
if __name__=='__main__':unittest.main()
