"""Generate local sample documents for the binary transport regression."""
import sys
from pathlib import Path
sys.path.insert(0,'dist/qa-doclibs2')
from docx import Document
from pptx import Presentation
from openpyxl import Workbook
from reportlab.pdfgen.canvas import Canvas
out=Path('dist/office20');out.mkdir(exist_ok=True)
d=Document();d.add_paragraph('Word-Proof-324');d.save(out/'sample.docx')
p=Presentation();p.slides.add_slide(p.slide_layouts[0]).shapes.title.text='Slides-Proof-455';p.save(out/'sample.pptx')
w=Workbook();w.active.append(['Excel-Proof-602',171]);w.save(out/'sample.xlsx')
c=Canvas(str(out/'sample.pdf'));c.drawString(80,600,'PDF-Proof-114');c.save()
(out/'sample.bin').write_bytes(bytes(range(256))*6000)
print([(f.name,f.stat().st_size) for f in out.iterdir()])
