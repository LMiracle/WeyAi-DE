from pathlib import Path
import sys,time,tempfile,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[3]/'de-client/resident'))
from model_bridge import ModelBridge
class Budget(unittest.TestCase):
    def test_tool_rounds(self):
        with tempfile.TemporaryDirectory() as tmp:
            b=ModelBridge(tmp,'a'*64,'local',9);b.bind_cost(2,10,False);b.activate(int(time.time())+60)
            for i in range(5):
                key=b.reserve_dsh('m-test',i,b.generation); b.receipt(key,10,4)
            with self.assertRaisesRegex(ValueError,'COST_LIMIT'):b.reserve_dsh('m-test',5,b.generation)
            with self.assertRaisesRegex(ValueError,'DUPLICATE_ORIGIN'):b.reserve_dsh('m-test',0,b.generation)
            generation=b.generation;b.pause()
            with self.assertRaisesRegex(ValueError,'REVOKED'):b.reserve_dsh('m-test',5,generation)
            self.assertEqual(b.used(),5);b.close()
if __name__=='__main__':unittest.main()
