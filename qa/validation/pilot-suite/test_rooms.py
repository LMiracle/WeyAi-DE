"""Exercise the same authorization predicate the packaged Cumora gate uses, without sending."""
from pathlib import Path
from types import SimpleNamespace
import sys, unittest
ROOT = Path(__file__).resolve().parents[3]
sys.path[:0]=[str(ROOT/'de-server/team'),str(ROOT/'demo')]
import live_web_inner as base


class TeamRooms(unittest.TestCase):
    def setUp(self):
        import member_rooms
        self.bind=member_rooms.bind
        self.im=SimpleNamespace(port=55555, group='g-sales', dm='d-sales', owner='A-backup', _tokens={})

    def test_member_visibility_and_direct(self):
        for actor in ('A-backup','A-peer'):
            base.ACTOR=actor
            gate=self.bind(base.NativeWeb,self.im,actor)
            allowed=gate._allowed
            mine=actor=='A-backup'
            self.assertEqual(gate.visible_rooms,{'g-sales','d-sales'} if mine else {'g-sales'})
            for room,ok in [('g-sales',True),('d-sales',mine),('d-finance',False),('d-other',False)]:
                url='/api/conversations/'+room+'/messages'
                self.assertEqual(allowed('GET',url,'limit=100',None),ok)
                self.assertEqual(allowed('POST',url,'',{'body':'您好！'}),ok)
                self.assertEqual(gate.destination({'method':'POST','target':url}),room if ok else None)
            self.assertFalse(allowed('POST','/api/conversations/direct','',{'otherId':'A-sales'}))
            self.assertFalse(allowed('POST','/api/conversations/g-sales/messages','',{'body':'x','member':'A-backup'}))

    def test_dm_no_tool_or_cross_post(self):
        base.ACTOR='A-backup'
        gate=self.bind(base.NativeWeb,self.im,base.ACTOR)
        url='/api/conversations/d-sales/messages'
        for body in ({'body':'核对本周退款'},{'body':'你好','quotedMessageId':'g-01'},
                     {'body':'您好！','extra':1},{'body':'你好'+' '*801},None):
            self.assertFalse(gate._allowed('POST',url,'',body))
        self.assertFalse(gate._allowed('POST',url,'before=1',{'body':'你好'}))
        self.assertTrue(gate._allowed('POST','/api/conversations/g-sales/messages','',{'body':'财务，请汇总本周退款。'}))
        self.assertIsNone(gate.destination({'method':'GET','target':url}))
        self.assertEqual(gate.consumers('d-sales'),('A-sales',))
        self.assertEqual(set(gate.consumers('g-sales')),{'A-sales','A-finance'})
        self.assertEqual(gate.consumers('other'),())

if __name__ == '__main__':unittest.main()
