import unittest
from verify_career_weekly_report import ROOT, report_facts, source_truth
from onboard_control import Error


class WeeklyReportLabels(unittest.TestCase):
    def test_pre_refund_parenthesis_is_gross_not_refund(self):
        truth = source_truth(ROOT / 'qa/fixtures/sales-week')
        for label in ('销售总额（扣退款前）', '销售总额（退款前）', '销售总额（扣除退款前）'):
            text = '本周'+label+'为230元，退款30元，销售净额200元。\n华东：销售额150元。\n华南：销售额80元。'
            with self.subTest(label=label):
                self.assertEqual(report_facts(text, truth)['全周'], truth['total'])
                with self.assertRaisesRegex(Error, 'WRONG_COLUMN_OR_AMOUNT'):
                    report_facts(text.replace('为230元', '为30元'), truth)
