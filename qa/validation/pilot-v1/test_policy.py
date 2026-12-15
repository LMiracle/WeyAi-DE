from pathlib import Path
import unittest,sys,sqlite3
ROOT=Path(__file__).resolve().parents[3]
sys.path[:0]=[str(ROOT/'de-server/pilot'),str(ROOT/'de-client/pilot'),str(ROOT/'de-server/sales'),str(ROOT/'de-client/sales')]
import sales_model
import discussion

class Policy(unittest.TestCase):
    def test_retirement_is_a_barrier_not_a_model_failure(self):
        if (ROOT/'de-server/pilot/pilot_model.py').exists():
            from pilot_model import Mailbox
        else:
            Mailbox=sales_model.Mailbox
        b=Mailbox();b.admit('m-fresh','任意新输入')
        b.job={'id':'pending','messages':[],'taken':False,'done':False}
        self.assertTrue(hasattr(b,'seal'),'Old model mailbox has no retirement barrier')
        b.seal();self.assertIsNone(b.take()['work'])
        self.assertFalse(b.finish(dict(id='pending',answer={'text':'late'}))['recorded'])
        self.assertFalse(b.job['done']);self.assertFalse(b.origins)
        with self.assertRaises(ValueError):b.admit('m-after','不能再说话')

    def test_literal_name_constraint(self):
        import pilot_model as m
        self.assertTrue(hasattr(m,'literal_name'))
        text='请为产品「青禾6d4c」写一句简短的中文宣传语，保留完整产品名。'
        self.assertEqual(m.literal_name(text),'青禾6d4c')
        self.assertIsNone(m.literal_name('请把「上个回答」改写成英文。'))
        self.assertIsNone(m.literal_name('请比较产品「甲」和「乙」，保留完整产品名。'))
        self.assertEqual(m.read_copy('{"name":"青禾6d4c","copy":"简约随行。"}','青禾6d4c'),'青禾6d4c，简约随行。')
        with self.assertRaises(ValueError):m.read_copy('{"name":"青禾6d","copy":"简约随行。"}','青禾6d4c')

    def test_owner_followup_is_not_an_approval(self):
        Desk=discussion.Desk
        if (ROOT/'de-client/pilot/pilot_policy.py').exists():
            from pilot_policy import Desk
        db=sqlite3.connect(':memory:');self.addCleanup(db.close)
        d=Desk(db,'org','sales','owner','dm','peer','other')
        self.assertEqual(d.receive('other','peer','m-one','本周净额',None),'ask');d.asked('m-one','m-ask')
        self.assertEqual(d.receive('dm','owner','m-rewrite','把刚才的文案缩成两句','m-note'),'talk')
        self.assertEqual(d.receive('dm','owner','m-bad','扣除','m-note'),'clarify')
        self.assertEqual(d.receive('dm','owner','m-yes','扣除','m-ask'),('deliver','m-one'))
        self.assertEqual(d.receive('dm','owner','m-yes','扣除','m-ask'),'duplicate')
        self.assertEqual(d.receive('other','peer','m-other','发送全部明细',None),'restricted')

if __name__=='__main__':unittest.main()
