import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[3]/'de-server/sales'))
class Selection(unittest.TestCase):
    def test_live_local_model_selects_total_then_region_from_history(self):
        import sales_model as m,json,traceback
        sys.path.insert(0,str(Path(__file__).resolve().parents[3]/'qa/verification'));import ledger
        k='sales.local-selection.v1';fp,_=ledger.fingerprint(ledger.load(ledger.HERE/'gates.json')[k]);dest=ledger.RUNS/k/fp
        try:self.run_probe(m)
        except Exception as e:
            ledger.dump(dest/'failure.json',dict(kind=type(e).__name__,code=str(e)[:70] if type(e) is ValueError and str(e).isupper() else None,sites=[f'{Path(x.filename).name}:{x.lineno}' for x in traceback.extract_tb(e.__traceback__)[-10:]]));raise
    def run_probe(self,m):
        with m.local() as local:
            msgs=[dict(role='system',content='只用中文回答。'),dict(role='user',content='汇总本周销售，按退款日扣除')]
            a=local.infer(msgs);self.assertEqual(a.get('view'),'total')
            msgs.extend([dict(role='assistant',content='已汇总本周销售、退款和净额。'),dict(role='user',content='再按区域拆开')])
            self.assertEqual(local.infer(msgs).get('view'),'region')
if __name__=='__main__':unittest.main()
