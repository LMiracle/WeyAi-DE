import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[3]/'de-server'/'tenant'))
from importlib import import_module
service=import_module('provision16')

class Price(unittest.TestCase):
    def test_partial(self):
        rates=service.rates16(dict(inputRate=125,outputRate=450))
        live=dict(used=2,tokens=dict(input=3,output=1,missing=1))
        self.assertEqual(service.price16(rates,live),dict(inputRate=125,outputRate=450,knownYuan='0.00000825',complete=False))
        live=dict(used=1,tokens=dict(input=3,output=1,missing=0))
        self.assertTrue(service.price16(rates,live)['complete'])
        self.assertIsNone(service.price16({},live))
        self.assertIsNone(service.price16(rates,{}))
    def test_invalid(self):
        for value in (True,-1,1.2,'0',100000001,None):
            with self.assertRaisesRegex(ValueError,'INVALID_RATE'):
                service.rates16(dict(inputRate=value,outputRate=1))
        with self.assertRaises(ValueError):service.rates16(dict(inputRate=1))
    def test_free_input(self):
        rates=service.rates16(dict(inputRate=0,outputRate=100000000))
        result=service.price16(rates,dict(used=100,tokens=dict(input=1,output=214748364700,missing=0)))
        self.assertEqual(result['knownYuan'],'214748364700.00000000')

if __name__=='__main__':unittest.main()
