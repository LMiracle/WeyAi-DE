import json,subprocess as sp,sys,unittest
from pathlib import Path
HERE=Path(__file__).resolve().parent
class Clauses(unittest.TestCase):
    def check(self,case):
        r=sp.run(['node',str(HERE/'clauses.mjs'),case],capture_output=True,timeout=10);self.assertEqual(r.returncode,0,r.stderr.decode(errors='replace'));self.assertEqual(json.loads(r.stdout),dict(ok=True,mode=case))
    def test_exact_text_and_noncontiguous_positions_from_same_choice(self):self.check('selection')
    def test_mention_only_indices_remain_in_original_message_coordinates(self):self.check('positions')
    def test_opt_in_observer_exposes_only_selected_positions_not_the_text(self):self.check('receipt')
if __name__=='__main__':unittest.main()
