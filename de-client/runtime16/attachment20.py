"""Project incoming attachments to bounded text for the employee's read tool."""
import io
import os
from pathlib import Path
import re
import subprocess
import sys
import zipfile

MAX_FILE=16*1024*1024  # Parser input only; never a transport limit.
MAX_TEXT=2*1024*1024
OFFICE={'.docx','.xlsx','.pptx','.pdf'}


def prepare(raw,suffix):
    if not 0<len(raw)<=MAX_FILE:raise ValueError('ATTACHMENT_SIZE')
    if suffix not in OFFICE:
        try:text=raw.decode('utf-8-sig')
        except UnicodeDecodeError:raise ValueError('ATTACHMENT_UNSUPPORTED') from None
        if any(ord(c)<32 and c not in '\n\t\r\f' for c in text):raise ValueError('ATTACHMENT_UNSUPPORTED')
        if not text.strip():raise ValueError('ATTACHMENT_NO_TEXT')
        return None if suffix in ('.csv','.tsv','.txt','.md') else text
    # No archive extraction to disk. Keep credentials and user paths out of the parser.
    try:
        p=subprocess.run([sys.executable,'-IB',str(Path(__file__).resolve()),suffix],input=raw,
                         stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=14,
                         env={'LANG':'C.UTF-8',**{k:os.environ[k] for k in ('SystemRoot','WINDIR') if k in os.environ}})
    except subprocess.TimeoutExpired:raise ValueError('ATTACHMENT_COMPLEX') from None
    if p.returncode:raise ValueError({2:'ATTACHMENT_NO_TEXT',3:'ATTACHMENT_COMPLEX',4:'ATTACHMENT_LOCKED'}.get(p.returncode,'ATTACHMENT_INVALID'))
    return p.stdout.decode('utf8')


def extract(raw,ext):
    if ext=='.pdf':
        from pypdf import PdfReader
        doc=PdfReader(io.BytesIO(raw))
        if doc.is_encrypted:raise SystemExit(4)
        if len(doc.pages)>400:raise SystemExit(3)
        for i,page in enumerate(doc.pages,1):
            text=page.extract_text()
            if text.strip():yield f'第 {i} 页\n{text}'
        return
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        entries=z.infolist()
        if len(entries)>3000 or sum(f.file_size for f in entries)>32*1024*1024:raise SystemExit(3)
        if any(f.flag_bits&1 for f in entries):raise SystemExit(4)
        if ext=='.xlsx':
            from openpyxl import load_workbook
            book=load_workbook(io.BytesIO(raw),read_only=True,data_only=False,keep_links=False)
            try:
                for sheet in book.worksheets:
                    if (sheet.max_row or 0)>100000 or (sheet.max_column or 0)>1024:raise SystemExit(3)
                    first=True
                    for index,row in enumerate(sheet.iter_rows(values_only=True),1):
                        if index>100000 or len(row)>1024:raise SystemExit(3)
                        cells='\t'.join('' if x is None else str(x) for x in row).rstrip()
                        if cells:
                            if first:yield '工作表：'+sheet.title
                            first=False
                            yield str(index)+'\t'+cells
            finally:book.close()
            return
        from defusedxml.ElementTree import fromstring
        parts=['word/document.xml'] if ext=='.docx' else sorted((n for n in z.namelist() if re.fullmatch('ppt/slides/slide[0-9]+[.]xml',n)),key=lambda n:int(n[16:-4]))
        if not parts:raise ValueError('missing content')
        for part in parts:
            root=fromstring(z.read(part),forbid_dtd=True)
            first=True
            for para in root.iter():
                if para.tag.split('}')[-1]!='p':continue
                text=''.join(t.text or '' for t in para.iter() if t.tag.split('}')[-1]=='t')
                if text.strip():
                    if first and ext=='.pptx':yield part.split('/')[-1].split('.')[0]
                    first=False
                    yield text


if __name__=='__main__':
    if sys.platform=='linux':
        import resource
        resource.setrlimit(resource.RLIMIT_AS,(384*1024**2,)*2)
        resource.setrlimit(resource.RLIMIT_CPU,(9,10))
        sys.path.insert(0,'/opt/sheet')
    size=0
    for item in extract(sys.stdin.buffer.read(MAX_FILE+1),sys.argv[1]):
        data=(item+'\n').encode('utf8');size+=len(data)
        if size>MAX_TEXT:raise SystemExit(3)
        sys.stdout.buffer.write(data)
    if not size:raise SystemExit(2)
