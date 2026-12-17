import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[3]/'de-client/resident'))
import agent_loop
class Explicit(unittest.TestCase):
    def test_command(self):
        for source in ['print(19 + 35)','print(173 * 319)','print(sum([2,3,5]))']:
            self.assertEqual(agent_loop.explicit('请用 Python 实际运行 '+source+'，打印计算结果。'),('python',source))
    def test_no_execution(self):
        for text in ['解释 Python print(1)','不要执行 Python print(2)','请用 Python 运行 print(1)，但不要实际执行','请用 Python 运行 print(1); x=2','请用 Python 运行 print(1) #示例','请用 Python 运行 print(1)\nprint(2)','请用 Python 运行 print(open("a").read())']:
            self.assertIsNone(agent_loop.explicit(text))
if __name__=='__main__':unittest.main()
