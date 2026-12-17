import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[3]/'deploy/enterprise16'))
from switch16 import switch

class Switch(unittest.TestCase):
    def test_issuer_fence(self):
        from types import SimpleNamespace
        for old,new in [('a','b'),('a',None),(None,'a')]:
            with self.assertRaisesRegex(ValueError,'ISSUER_MISMATCH'):
                switch(SimpleNamespace(name='source',issuer=old),SimpleNamespace(name='dest',issuer=new),lambda:None)
    def test_failed_gate(self):
        events=[]
        class Stack:
            def __init__(self,name):self.name=name
            def stopped(self):events.append(self.name+' stopped')
            def start(self):events.append(self.name+' start')
            def stop(self):events.append(self.name+' stop')
        def reject():raise RuntimeError('REJECTED')
        with self.assertRaisesRegex(RuntimeError,'REJECTED'):
            switch(Stack('old'),Stack('new'),reject)
        self.assertEqual(events,['old stopped','new stopped','new start','new stop','new stopped','old start'])
    def test_uncertain_stop(self):
        from unittest.mock import Mock
        old=Mock(name='old');new=Mock(name='new');new.start.side_effect=RuntimeError('START')
        new.stopped.side_effect=[None,RuntimeError('STILL_RUNNING')]
        with self.assertRaisesRegex(RuntimeError,'STILL_RUNNING'):switch(old,new,lambda:None)
        old.start.assert_not_called()
if __name__=='__main__':unittest.main()
