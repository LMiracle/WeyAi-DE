import io, sys, unittest
from pathlib import Path
R=Path(__file__).resolve().parents[3];sys.path[:0]=[str(R/'de-client/service'),str(R/'de-server/release')]
from ledger import Refused
from ssh_gateway import parse_request
class Contracts(unittest.TestCase):
    def test_presence_is_read_only_command(self):
        self.assertEqual(parse_request('de-release presence '+'c'*64),('presence','c'*64))
    def test_projection(self):
        from presence import observe
        t={'tenant':'A','employee':'sales','host':'server','instance':'i','im':'im'};v={'deployment':'installed_verified','digest':'a'*64,'release':{'target':t}};good={'release':v['digest'],'target':t,'computer':'device','worker':'a'*32,'im_online':True};calls=[]
        def fetch(d):calls.append(d);return good
        self.assertEqual(observe(v,'device',fetch),good);self.assertIsNone(observe(v,'different',fetch)['im_online']);self.assertIsNone(observe({**v,'deployment':None},'device',fetch)['im_online']);self.assertEqual(len(calls),2)
        def lost(_):raise Refused('SSH_CONNECTION_OR_AUTH')
        self.assertIsNone(observe(v,'device',lost)['im_online'])
        self.assertIsNone(observe(v,'device',lambda _:{**good,'extra':'not public'})['im_online'])
    def test_ping_is_not_a_message(self):
        from resident import events
        self.assertEqual(list(events(io.BytesIO(b': ping 10\n\nevent: ready\ndata: {"agentId":"s"}\n\n'))),[('ping',None),('ready',{'agentId':'s'})])
    def test_only_new_after_confirmed_reply(self):
        from resident import choose
        rows=[{'id':'m1','sequence':1},{'id':'r1','sequence':3},{'id':'m2','sequence':7}];self.assertEqual(choose(rows,('r1',3)),rows[2]);self.assertIsNone(choose(rows,None));self.assertIsNone(choose(rows,('r1',4)));self.assertIsNone(choose(rows[:2],('r1',3)));self.assertIsNone(choose(rows+[rows[-1]],('r1',3)));self.assertEqual(choose(rows[:1],None),rows[0])
if __name__=='__main__':unittest.main()
