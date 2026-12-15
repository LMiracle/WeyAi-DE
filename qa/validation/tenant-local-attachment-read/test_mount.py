from pathlib import Path
import shutil,subprocess,tempfile,unittest
ROOT=Path(__file__).resolve().parents[3];CACHE=ROOT/'de-im/.t02-cache/runtime';PATCH=ROOT/'de-im/patches/member-local-attachment-read.patch'
class ProductionMount(unittest.TestCase):
    def test_patch_replaces_public_upload_root_and_connects_refresh(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp)
            for f in ('server/src/index.ts','server/src/api/router.ts'):
                p=d/f;p.parent.mkdir(exist_ok=True,parents=True);shutil.copy(CACHE/f,p)
            r=subprocess.run(['git','apply',str(PATCH)],cwd=d,capture_output=True);self.assertEqual(r.returncode,0,r.stderr.decode(errors='replace'))
            boot=(d/'server/src/index.ts').read_text();router=(d/'server/src/api/router.ts').read_text();guard=(d/'server/src/attachments/local-chat-access.ts').read_text()
            self.assertNotIn("express.static(UPLOAD_DIR",boot);self.assertEqual(boot.count('mountLocalChatFiles(app)'),1);self.assertIn('canReadLocalChatFile(',router.split("api.post('/uploads/refresh-url'")[1].split('api.get(')[0]);self.assertIn("app.use('/uploads',",guard);self.assertNotIn('express.static(UPLOAD_DIR',guard)
if __name__=='__main__':unittest.main()
