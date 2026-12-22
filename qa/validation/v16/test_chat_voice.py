import unittest,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[3]/'de-client/resident'))
from chat_voice import bubbles, deliverable

class Chat(unittest.TestCase):
    def test_plain(self):
        self.assertEqual(bubbles('进度呢','## **进展**\n\n- 已经发了。\n\n- 明天再跟。'),['已经发了。','明天再跟。'])
        self.assertEqual(bubbles('最近如何','好。'),['好。'])
        self.assertEqual(bubbles('发代码','```py\nprint(1)\n```'),['```py\nprint(1)\n```'])
    def test_delivery(self):
        for q in ('说一下怎么做','看一下会议.md','不要生成文档，只说结论','什么是 Markdown？','帮我分析附件'):
            self.assertFalse(deliverable(q),q)
        for q in ('请生成一份简报发给我','导出为 Markdown','写成文档','给我一个文件','请创建abc.md'):
            self.assertTrue(deliverable(q),q)
    def test_bounds(self):
        self.assertEqual(bubbles('只回复原文','**收到**'),['**收到**'])
        self.assertEqual(len(bubbles('情况呢','第一条。\n\n第二条。\n\n第三条。\n\n第四条。')),3)
        self.assertEqual(bubbles('总额','金额为 -12.50 元。'),['金额为 -12.50 元。'])
    def test_burst_boundaries(self):
        from chat_voice import burst
        def row(seq,body,**kw):return dict(id='m-'+str(seq),sequence=seq,author_id='a',kind='text',body=body,created_at='2026-12-22T10:00:0'+str(seq)+'Z',**kw)
        rows=[row(1,'帮我看看'),row(2,'昨天的订单'),row(3,'只看华南')]
        self.assertEqual(len(burst(rows,'a')),3)
        for other in (row(4,'三秒后'),row(2,'附件',attachments=[{}]),row(2,'引用',quoted_message_id='m-0'),row(2,'查知识库：测试'),row(2,'导出文件'),dict(rows[1],author_id='b')):
            self.assertEqual(len(burst([rows[0],other],'a')),1)
    def test_followup(self):
        from chat_voice import follow_up
        self.assertTrue(follow_up('那明天呢？'));self.assertFalse(follow_up('@小张 那明天呢？'))
        self.assertFalse(follow_up('谁来跟进新的合同'))
