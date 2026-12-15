"""Fast fail-closed protocol tests. Real socket/SQL checks are in --fixture."""
import copy
import runpy
import unittest
from pathlib import Path

class Protocol(unittest.TestCase):
    def setUp(self):
        self.d = runpy.run_path(str(Path(__file__).with_name('driver.py')))

    def test_frame_rejects_duplicate_or_extra_keys(self):
        for line in [b'{"op":"start","op":"start"}\n', b'{"op":"start","unused":1}\n', b'{}', b'[]\n']:
            with self.subTest(line=line), self.assertRaises(ValueError): self.d['command'](line)
        self.assertEqual(self.d['command'](b'{"op":"start"}\n'), {'op':'start'})

    def test_sql_amounts_tied_to_region_and_metric(self):
        check = runpy.run_path(str(Path(__file__).with_name('amounts.py')))['check']
        truth = {'total':dict(sales=230,refunds=30,net=200),'华东':dict(sales=150,refunds=20,net=130),'华南':dict(sales=80,refunds=10,net=70)}
        total='本周销售230元，退款30元，净额200元。'
        regions='华东：销售150元，退款20元，净额130元；华南：销售80元，退款10元，净额70元。'
        self.assertTrue(check(total,regions,truth))
        self.assertFalse(check(total,regions.translate(str.maketrans('东南','南东')),truth))
        self.assertFalse(check(total.replace('销售230元，退款30元','销售30元，退款230元'),regions,truth))
        self.assertFalse(check(total,regions.replace('销售150元','销售150.1元'),truth))

    def test_bound_input_and_disclosure_fail_before_io(self):
        a = dict(org_id='A', employee='A-sales', author='A-requester', conversation='dm-1', message_id='m-1', text='帮我汇总本周销售。')
        other = dict(a, message_id='m-2')
        session = self.d['_Chat'](None, None)
        session.stage = 'ask'; session.initial = copy.deepcopy(a)
        for source, body in [(other, '问？'), (a,'SYNTH-A-MANAGER-ONLY'), (a,'  '),(a,'--as'),(a,'x'+chr(0))]:
            with self.subTest(body=body), self.assertRaises(ValueError): session.ask(source,body)
        with self.assertRaises(ValueError): session.regions(a,'华东')
        self.assertEqual(session.stage, 'ask')

if __name__ == '__main__': unittest.main()
