from pathlib import Path
import sys,unittest,hashlib,json
ROOT=Path(__file__).resolve().parents[3]
sys.path[:0]=[str(ROOT/'de-server/tenant'),str(ROOT/'de-client/team'),str(ROOT/'de-server/team')]
from runtime_gate import RuntimeGate
from store import Problem

class Scope(unittest.TestCase):
    def test_scoped_group_requires_explicit_host(self):
        gate=object.__new__(RuntimeGate)
        self.assertTrue(hasattr(gate,'require_supported'),'runtime has no scoped group activation path')
        cfg=dict(tenant='test',workspace='A',employee='A-finance',revision=2,profile=dict(groups=['g'],skills=[],plugins=[]))
        gate.d=object()
        with self.assertRaisesRegex(Problem,'TEXT_ONLY_PROFILE_REQUIRED'):gate.require_supported(cfg,'a'*64)
        gate.require_supported(dict(cfg,profile=dict(groups=[],skills=[],plugins=[])),'a'*64)

    def test_role_archive_and_approval_are_not_interchangeable(self):
        import team_bundle as b
        self.assertEqual(set(b.PINS),{'A-sales','A-finance'})
        self.assertEqual(len(set(b.PINS.values())),2)
        for emp in b.PINS:
            p=b.draft(emp,'g');self.assertIn(b.PINS[emp],p['rules']);self.assertTrue(b.allowed(emp,p,'g'))
            other=next(e for e in b.PINS if e!=emp)
            for delta in (dict(groups=['g','h']),dict(groups=[]),dict(host=b.draft(other,'g')['host']),dict(skills=['x']),dict(rules=b.draft(other,'g')['rules'])):
                self.assertFalse(b.allowed(emp,p|delta,'g'))
            self.assertFalse(b.allowed(other,p,'g'))
            files=b.read(emp);self.assertEqual(json.loads(files['role.json'])['employee'],emp)
            self.assertIn('tenant_worker.py',files)
            if emp=='A-sales':self.assertEqual(len(files['refunds.csv'].splitlines()),1)
            else:self.assertTrue(all(row.endswith(b',0') for row in files['sales.csv'].splitlines()[1:]))

    def test_dispatch_and_disclosure(self):
        from team_policy import decide,render
        def actions(s):return [decide(e,s) for e in ('A-sales','A-finance')]
        self.assertEqual(actions('销售，请统计本周销售；财务，请核对本周退款。'),['work','work'])
        self.assertEqual(actions('销售和财务，请分别统计本周销售额和退款额'),['work','work'])
        for q in ('@A-finance 请核对本周退款','财务，帮我核对本周退款','财务，本周退款是多少？'):
            self.assertEqual(actions(q),['yield','work'])
        for q in ('运营，请核对本周退款。','你们谁来核对本周退款？'):
            self.assertEqual(actions(q),['clarify','yield'])
        for q in ('财务做了这份表','这份表是财务做的','周末愉快','@A-peer 请核对本周销售','@A-sales 请统计本周退款','销售，请查上周销售','财务，别查本周退款','更正：销售，请停止统计本周销售'):
            self.assertEqual(actions(q),['yield','yield'])
        self.assertEqual(render('A-finance',dict(sales=0,refunds=17,net=-17)),'本周退款额17元。')
        with self.assertRaises(ValueError):render('A-finance',dict(sales=20,refunds=17,net=3))

if __name__=='__main__':unittest.main()
