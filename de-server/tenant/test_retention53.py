import unittest
import test_oneclick51
from schedule53 import Schedules
from retention53 import Retention, classify

class TestRetention(unittest.TestCase):
    def setUp(self):
        self.fx=test_oneclick51.OneClick();self.fx.setUp();self.addCleanup(self.fx.doCleanups)
        Schedules(self.fx.u,lambda t,e:True)
        self.body=dict(tenantId='test',id=self.fx.e,days=7,keep=2,revision=0)
        self.r=Retention(self.fx.u)
    def test_settings(self):
        self.assertEqual(self.r.get('test',self.fx.e)['days'],0)
        for bad in [dict(keep=0),dict(days=-1),dict(days=True),dict(delete=True),dict(tenantId='other')]:
            with self.assertRaises(ValueError):self.r.save('test',dict(self.body,**bad))
        saved=self.r.save('test',self.body)
        self.assertEqual(saved,Retention(self.fx.u).get('test',self.fx.e))
        with self.assertRaises(ValueError):self.r.save('test',self.body)
        with self.assertRaises(ValueError):self.r.save('other',dict(self.body,tenantId='other'))
    def test_preview_all_history_and_holds(self):
        rows=[dict(taskId=str(i),source='image',target='image',received=1,validation='verified') for i in range(35)]
        rows[2]['received']=999999;rows[3]['validation']='pending';rows[4]['validation']='failed';rows[5]['target']='other'
        snapshot=repr(rows)
        result=classify(rows,dict(days=7,keep=2),set(str(i) for i in range(35)),{'6','7'},1000000)
        self.assertEqual([x['taskId'] for x in result if x['reason']=='eligible'],[str(i) for i in range(8,35)])
        self.assertEqual(repr(rows),snapshot)
        for scheduled,days in [(set(),1),({'1','2','3'},0)]:
            self.assertFalse(any(x['reason']=='eligible' for x in classify(rows,dict(days=days,keep=1),scheduled,set(),1000000)))
    def test_keep_verified_even_if_newest_failed(self):
        rows=[dict(taskId=str(i),source='a',target='a',received=1,validation=v) for i,v in enumerate(['failed',None,'verified','verified'])]
        result=classify(rows,dict(days=1,keep=1),set('0123'),set(),1000000)
        self.assertEqual([x['taskId'] for x in result if x['reason']=='eligible'],['3'])
