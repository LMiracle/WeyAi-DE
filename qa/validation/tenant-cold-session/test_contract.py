from pathlib import Path
from hashlib import sha256
import json,sys,unittest
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT/'de-client/conversation'));import cold_session as cs
H=lambda b:sha256(b).hexdigest();sid='de-'+'a'*24
class Evidence(unittest.TestCase):
    def setUp(self):
        self.scope={'tenant':'A','workspace':'ws','employee':'sales','room':'dm-1','instance':'host-1'};self.msg='m-source';self.lines=[{'type':'session','id':sid,'version':4,'cwd':'/work','isSeeded':False,'delegationDepth':0},{'type':'turn/start','data':{'turn':1}},{'type':'user/message','data':{'role':'user','source':{'kind':'user'},'id':self.msg,'content':[{'type':'text','text':'input'}]}},{'type':'assistant/message','data':{'turn':1,'message':{'role':'assistant','content':[{'type':'text','text':'answer'}]}}},{'type':'turn/end','data':{'turn':1,'reason':{'kind':'completed'}}}];self.memory=b'private-seed'
    def raw(self):return b''.join((json.dumps(x)+'\n').encode() for x in self.lines)
    def pins(self):return dict(format='de-cold-text-evidence/1',scope=self.scope,session=sid,message_id=self.msg,generation=4,log_sha256=H(self.raw()),profile_sha256='c'*64,memory_sha256=H(self.memory),user_sha256=H(b'input'),assistant_sha256=H(b'answer'))
    def check(self,p=None):return cs.inspect(p or self.pins(),self.scope,'c'*64,self.raw(),self.memory)
    def denied(self,p=None):
        with self.assertRaises(cs.Refused):self.check(p)
    def test_summary_no_plaintext_or_dispatch(self):
        r=self.check();self.assertTrue(r['settled_text_verified']);self.assertFalse(r['resume_authorized']);self.assertFalse(any(s in json.dumps(r) for s in ['private-seed','"answer"','"input"']))
    def test_wrong_employee_room_instance_or_revision(self):
        for k in self.scope:self.denied(self.pins()|{'scope':self.scope|{k:'other'}})
        self.denied(self.pins()|{'profile_sha256':'d'*64})
    def test_log_and_seed_must_match_independent_pins(self):
        for k in ('user_sha256','assistant_sha256','memory_sha256','log_sha256'):self.denied(self.pins()|{k:'f'*64})
    def test_incomplete_or_second_turn_not_settled(self):
        p=self.lines.pop();self.denied();self.lines.extend([p,{'type':'turn/start','data':{'turn':2}}]);self.denied()
    def test_foreign_session_or_generation(self):
        self.lines[0]['version']=5;self.denied();self.lines[0]['version']=4;self.lines[0]['id']='another';self.denied()
    def test_plugin_input_is_not_a_user_message(self):
        self.lines[2]['data']['source']['kind']='plugin:history';self.denied()
    def test_truncated_or_duplicate_json_not_accepted(self):
        for b in (self.raw()[:-1],self.raw().replace(b'"version": 4',b'"version": 7, "version": 4')):
            with self.assertRaises(cs.Refused):cs.inspect(self.pins()|{'log_sha256':H(b)},self.scope,'c'*64,b,self.memory)
if __name__=='__main__':unittest.main()
