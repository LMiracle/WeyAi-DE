import runpy,sys,unittest
from pathlib import Path
from unittest.mock import Mock
H=Path(__file__).resolve().parent;sys.path.insert(0,str(H));from joined import exercise
f=runpy.run_path(str(H/'test_join.py'))
class Dispatch(unittest.TestCase):
 def test_no_premature_tool_on_missing_midpoint_or_bad_quote(self):
  for mid,choice in [(dict(f['midpoint'](),sqlVerified=False),f['choice']()),(f['midpoint'](),dict(f['choice'](),questionId='nonexistent'))]:
   im=Mock();call=Mock();im.ambiguous.return_value=mid;im.confirm.return_value=choice
   with self.assertRaises(ValueError):exercise(im,call,{'turns':[]})
   call.assert_not_called();im.finish.assert_not_called()
 def test_no_completion_if_model_call_fails(self):
  im=Mock();im.ambiguous.return_value=f['midpoint']();im.confirm.return_value=f['choice']();call=Mock(side_effect=ValueError('FAIL'))
  with self.assertRaisesRegex(ValueError,'FAIL'):exercise(im,call,{'turns':[]})
  im.finish.assert_not_called()
if __name__=='__main__':unittest.main(verbosity=2)
