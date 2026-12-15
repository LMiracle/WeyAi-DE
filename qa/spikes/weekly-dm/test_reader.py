import csv,json,runpy,tempfile,unittest
from pathlib import Path
H=Path(__file__).resolve().parent; F=H.parents[1]/'fixtures'/'sales-week'
class Reader(unittest.TestCase):
 def setUp(self):self.w=runpy.run_path(str(H/'reader.py'));self.data={f:(F/f).read_bytes() for f in ('sales.csv','refunds.csv')};self.oracle=json.loads((F/'expected.json').read_bytes())
 def call(self,kind='total'):return self.w['aggregate'](self.data,kind)
 def test_frozen_totals(self):self.assertEqual(self.call(),self.oracle['total']);self.assertEqual(self.call('region'),self.oracle['byRegion'])
 def test_not_hardcoded_previous_order_refund_and_cutoff(self):
  self.data['refunds.csv']=self.data['refunds.csv'].replace(b'00+08:00,20',b'00+08:00,25').replace(b'00+08:00,7',b'00+08:00,77');self.assertEqual(self.call()['net'],195);self.assertEqual(self.call('region')['华东']['refunds'],25)
 def test_reject_orphan_and_duplicates(self):
  orig=self.data['refunds.csv'];self.data['refunds.csv']=orig.replace(b'R0,O0',b'R0,OO');
  with self.assertRaises(ValueError):self.call()
  self.data['refunds.csv']=orig.replace(b'R1,O3',b'R0,O3');
  with self.assertRaises(ValueError):self.call()
 def test_schema_and_unit_validation(self):
  orig=self.data['sales.csv'];
  for before,after in [(b'sold_at',b'stuff'),(b'08:00,',b'00:00,'),(b',100',b',nan')]:
   self.data['sales.csv']=orig.replace(before,after)
   with self.assertRaises(ValueError):self.call()
 def test_no_arbitrary_output_shape(self):
  with self.assertRaises(ValueError):self.call('raw')
if __name__=='__main__':unittest.main(verbosity=2)
