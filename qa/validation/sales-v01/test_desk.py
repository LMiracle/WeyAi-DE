import sys,unittest,sqlite3
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[3]/'de-client/sales'))
class Discussion(unittest.TestCase):
    def setUp(self):
        import discussion as d
        self.d=d; self.db=sqlite3.connect(':memory:'); self.addCleanup(self.db.close)
        self.desk=d.Desk(self.db,'t','emp','owner','o','peer','p')
        self.ask=lambda mid:self.desk.receive('p','peer',mid,'本周销售净额是多少？',None)
    def test_two_origins_need_exact_quote(self):
        for n in ('1','2'):
            self.assertEqual(self.ask(n),'ask');self.desk.asked(n,'q'+n)
        for ref in (None,'other'):
            self.assertEqual(self.desk.receive('o','owner','d'+str(ref),'按退款日扣除',ref),'clarify')
        self.assertEqual(self.desk.receive('o','owner','d','按退款日扣除','q2'),('deliver','2'))
        self.assertEqual(self.desk.receive('o','owner','e','扣除','q2'),'clarify')
        self.assertEqual(self.desk.receive('o','owner','f','扣除','q1'),('deliver','1'))
    def test_wrong_identity_room_and_negative_do_not_decide(self):
        self.ask('a');self.desk.asked('a','q')
        for i,(r,u) in enumerate([('o','peer'),('p','owner'),('x','owner'),('o','namesake')]):
            self.assertEqual(self.desk.receive(r,u,'u'+str(i),'扣除','q'),'ignore')
        self.assertEqual(self.desk.receive('o','owner','no','不要按退款日扣除','q'),'clarify')
        self.assertEqual(self.desk.receive('o','owner','yes','按退款日扣除。','q'),('deliver','a'))
    def test_duplicate_and_changed_binding(self):
        self.ask('x');self.assertEqual(self.ask('x'),'duplicate')
        with self.assertRaises(ValueError):self.d.Desk(self.db,'other','emp','owner','o','peer','p')
    def test_peer_cannot_query_region_or_approve(self):
        for mid,text in [('x','按区域拆开'),('y','按退款日扣除'),('z','你好')]:
            self.assertEqual(self.desk.receive('p','peer',mid,text,None),'restricted')
        self.assertEqual(self.desk.receive('o','owner','z2','你好',None),'talk')
    def test_only_tool_results_and_minimum_disclosure(self):
        d=self.d;call=dict(view='total',result=dict(sales=59,refunds=4,net=55),is_error=False,data_reads={'sales.csv':1,'refunds.csv':1})
        self.assertEqual(d.render(call,True),'按退款日扣除，本周销售净额 55 元。')
        self.assertIn('销售 59 元',d.render(call,False))
        for bad in (dict(is_error=True),dict(data_reads={}),dict(result=dict(net=12)),dict(view='region')):
            with self.assertRaises(ValueError):d.render(call|bad,True)
if __name__=='__main__':unittest.main()
