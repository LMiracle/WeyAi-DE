from pathlib import Path
import json, subprocess, sys, unittest
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'de-client/runtime16'))
from runtime16 import validate, config
class Runtime(unittest.TestCase):
    def test_product(self):
        lock=json.loads((ROOT/'de-client/runtime16/runtime.lock.json').read_text())
        archive=ROOT/'dist/dsh16/runtime.tar.gz'
        validate(archive,lock)
        for key in ['sha256','source','engine','platform','product']:
            with self.subTest(key=key),self.assertRaises(ValueError): validate(archive,{**lock,key:'wrong'})
    def test_search(self):
        p=config('QA','http://127.0.0.1:19801/v1','gpt-6.2-sol',['tool-fs-search'])
        items=next(x for x in p if x['id']=='preset-standard')['config']['plugins']
        self.assertIs(items[-1].get('config',{}).get('sampleOverCapGlobResults'),False)
    def test_profile(self):
        p=config('员工小夏','http://127.0.0.1:19801/v1','qwen3:4b')
        self.assertIn('员工小夏',json.dumps(p,ensure_ascii=False))
        self.assertTrue(any(x.get('id')=='hmr' and x.get('disabled') for x in p))
        with self.assertRaises(ValueError):config('员工','https://external.invalid/v1','qwen3:4b')
if __name__=='__main__': unittest.main()
