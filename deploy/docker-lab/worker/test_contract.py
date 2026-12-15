"""Small red/green contract independent of real pairing and provider traffic."""
import unittest

from sidecar import model_reply


class Contract(unittest.TestCase):
    def request(self, text):
        return dict(model='deployment-chat', stream=True, messages=[
            {'role': 'system', 'content': 'synthetic test system block'},
            {'role': 'user', 'content': [{'type': 'text', 'text': text}]},
        ])

    def test_known_and_new_amounts(self):
        for a, b, result in [(104, 207, '合计311元。'), (315, 409, '合计724元。'), (1, 20, '合计21元。')]:
            with self.subTest(a=a, b=b):
                self.assertEqual(result, model_reply(self.request(f'请汇总两笔合成金额：{a}元和{b}元，只返回合计。')))

    def test_non_fixture_and_tools_are_rejected(self):
        with self.assertRaises(ValueError):
            model_reply(self.request('not a synthetic sum'))
        with self.assertRaises(ValueError):
            model_reply(dict(self.request('请汇总两笔合成金额：104元和207元，只返回合计。'), tools=[{}]))
