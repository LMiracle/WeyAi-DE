from pathlib import Path
import shutil,subprocess,tempfile,unittest
ROOT=Path(__file__).resolve().parents[3]; SOURCE=ROOT/'qa/spikes/weekly-ui/work/source'; PATCH=ROOT/'de-im/patches/member-local-attachment-web.patch'
class Wiring(unittest.TestCase):
    def test_real_message_card_intercepts_local_attachments_before_legacy_renderer(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);q=Path('src/components/Message.tsx');(p/q).parent.mkdir(parents=True);shutil.copyfile(SOURCE/q,p/q);z=subprocess.run(['git','apply',str(PATCH)],cwd=p,capture_output=True);self.assertEqual(z.returncode,0,z.stderr.decode(errors='replace'));src=(p/q).read_text(encoding='utf-8');body=src.split('function AttachmentCard(')[1].split('/* ============== email')[0];self.assertLess(body.index('<ProtectedChatAttachment'),body.index('<SingleAttachmentCard'));self.assertIn('room={msg.conversationId}',body);self.assertTrue((p/'src/components/ProtectedChatAttachment.tsx').is_file())
if __name__=='__main__':unittest.main()
