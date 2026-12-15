import sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from campaign import launch

class Suite(unittest.TestCase):
    def test_sales_business(self):
        launch('pilot.suite-sales-business.v1')

if __name__=='__main__':unittest.main()
