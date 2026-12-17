"""Bounded XLSX input; export a new values-only report, never the source archive."""
import re
from io import BytesIO
from decimal import Decimal, localcontext
from zipfile import ZipFile, BadZipFile
from openpyxl import load_workbook, Workbook
from openpyxl.xml import DEFUSEDXML
from openpyxl.styles import Font, PatternFill


def check(ok, code):
    if not ok:
        raise ValueError(code)


def report(data, question):
    check(DEFUSEDXML and 0 < len(data) <= 524288, 'SHEET_SIZE')
    check(re.search('汇总|求和|合计|排名|排行',question), 'SHEET_TASK')
    try:
        with ZipFile(BytesIO(data)) as archive:
            parts=archive.infolist()
            check(len(parts)<=128 and sum(p.file_size for p in parts)<=8*1024*1024,'SHEET_SIZE')
            check(len(set(archive.namelist()))==len(parts) and all(not p.filename.lower().endswith('.bin') for p in parts),'SHEET_FORMAT')
        source=load_workbook(BytesIO(data), read_only=True, keep_links=False, data_only=False)
    except BadZipFile:
        raise ValueError('SHEET_FORMAT') from None
    try:
        check(len(source.worksheets)==1,'SHEET_SELECT_ONE')
        sheet=source.worksheets[0]
        check(1<(sheet.max_row or 0)<=10001 and 2<=(sheet.max_column or 0)<=64,'SHEET_RANGE')
        rows=sheet.iter_rows(max_row=sheet.max_row,max_col=sheet.max_column)
        head=next(rows)
        check(all(c.data_type=='s' and isinstance(c.value,str) and c.value.strip() for c in head),'SHEET_HEADER')
        labels=[c.value.strip() for c in head]
        check(len(set(labels))==len(labels),'SHEET_HEADER')
        group=[i for i,label in enumerate(labels) if '按'+label in question or '根据'+label in question]
        check(len(group)==1,'SHEET_GROUP')
        g=group[0];values=[i for i,label in enumerate(labels) if i!=g and label in question]
        check(len(values)==1,'SHEET_COLUMN')
        v=values[0];totals={}
        with localcontext() as ctx:
            ctx.prec=40
            for row in rows:
                a,b=row[g],row[v]
                if all(c.value is None for c in row):continue
                check(a.data_type in ('n','s') and b.data_type in ('s','n') and a.value is not None,'SHEET_VALUE')
                key=str(a.value).strip();number=str(b.value).strip()
                check(0<len(key)<=100 and re.fullmatch(r'[+-]?\d{1,15}(?:\.\d{1,10})?',number),'SHEET_VALUE')
                totals[key]=totals.get(key,Decimal(0))+Decimal(number)
                check(len(totals)<=2000,'SHEET_SIZE')
        check(totals,'SHEET_EMPTY')
    finally:
        source.close()
    ranked=bool(re.search('排名|排行|降序|升序|排序',question))
    items=list(totals.items())
    if ranked:items.sort(key=lambda pair:pair[1],reverse='升序' not in question)
    book=Workbook();out=book.active;out.title='汇总'
    out.append([labels[g],labels[v]]+(['排名'] if ranked else []))
    for cell in out[1]:
        cell.data_type='s';cell.font=Font(bold=True,color='FFFFFF');cell.fill=PatternFill('solid',fgColor='15665D')
    for i,(key,total) in enumerate(items,1):
        check(len(total.normalize().as_tuple().digits)<=15,'SHEET_PRECISION')
        out.append([key,total]+([i] if ranked else []));out.cell(i+1,1).data_type='s'
    out.freeze_panes='A2';out.auto_filter.ref=out.dimensions
    out.column_dimensions['A'].width=26;out.column_dimensions['B'].width=22
    buf=BytesIO();book.save(buf);check(buf.tell()<=524288,'SHEET_SIZE')
    return buf.getvalue()
