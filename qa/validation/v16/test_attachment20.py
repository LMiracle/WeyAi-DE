import sys,unittest,tempfile,io,zipfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[3]/'de-client/runtime16'))
from attachment20 import prepare
class Attachments(unittest.TestCase):
    def test_documents(self):
        for ext,marker in [('docx','Word-Proof-324'),('xlsx','Excel-Proof-602'),('pptx','Slides-Proof-455'),('pdf','PDF-Proof-114')]:
            with self.subTest(ext=ext):
                raw=Path('dist/office20/sample.'+ext).read_bytes()
                self.assertIn(marker,prepare(raw,'.'+ext))
    def test_refuse(self):
        for ext,raw in [('.bin',b'\x00\xff'),('.pdf',b'notpdf'),('.docx',b'bad'),('.txt',b'\x00'),('.doc',b'\xd0\xcf')]:
            with self.assertRaisesRegex(ValueError,'^ATTACHMENT_'):prepare(raw,ext)
    def test_text(self):
        self.assertIsNone(prepare('文件内容'.encode(),'.txt'))
        self.assertEqual(prepare('普通文本'.encode(),'.custom'),'普通文本')
    def test_bomb(self):
        stream=io.BytesIO()
        with zipfile.ZipFile(stream,'w',zipfile.ZIP_DEFLATED) as z:z.writestr('word/document.xml','X'*35000000)
        with self.assertRaisesRegex(ValueError,'ATTACHMENT_'):prepare(stream.getvalue(),'.docx')
if __name__=='__main__':unittest.main()
