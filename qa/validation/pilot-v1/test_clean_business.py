from pathlib import Path
import sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parent))
import test_clean_room as checks
if __name__ == '__main__':
    unittest.main(module=checks,defaultTest='CleanRoom.test_frozen_employee_lifecycle')
