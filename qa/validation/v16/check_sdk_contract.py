import runpy,json,sys,tempfile,unittest,zipfile
from pathlib import Path
module=runpy.run_path(str(Path(__file__).resolve().parents[3]/'de-client/runtime16/stage_sdk.py'))
stage,verify,check_manifest=(module[n] for n in ('stage','verify','check_manifest'))

class Contract(unittest.TestCase):
    def test_valid(self):
        with tempfile.TemporaryDirectory(dir=artifact.parent) as tmp:
            dest=Path(tmp)/'stage';stage(artifact,dest);verify(dest)
            with self.assertRaises(FileExistsError):stage(artifact,dest)
            (dest/'memory/index.mjs').write_bytes(b'changed')
            with self.assertRaises(ValueError):verify(dest)
    def test_invalid(self):
        with tempfile.TemporaryDirectory(dir=artifact.parent) as tmp:
            root=Path(tmp);bad=root/'bad.zip';bad.write_bytes(b'invalid')
            with self.assertRaisesRegex(ValueError,'SDK_DIGEST'):stage(bad,root/'stage')
            self.assertFalse((root/'stage').exists())
    def test_version(self):
        with zipfile.ZipFile(artifact) as z:
            m=json.loads(z.read('manifest.json'));check_manifest(m,z.namelist())
            for k,v in [('engine','0.3.0-rc.3'),('platform','win-x64'),('profile','other')]:
                with self.assertRaises(ValueError):check_manifest(dict(m,runtime={**m['runtime'],k:v}),z.namelist())
            for name in ('../outside','.env','manifest.json'):
                with self.assertRaises(ValueError):check_manifest(m,z.namelist()+[name])
if __name__=='__main__':
    artifact=Path(sys.argv.pop(1));unittest.main()
