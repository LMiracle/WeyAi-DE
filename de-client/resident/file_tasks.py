"""One model decision, one fixed offline workbook job. No workbook observation goes to inference."""
import base64
import json
import re
import secrets
import subprocess
from pathlib import PurePosixPath

from agent_loop import POLICY

_RULES = '''只输出一个JSON，不编造数据。按最终交付要求选动作：
需要排序、排名时（即使同时要求汇总），用 {"tool":"rank","group":"分组列名","value":"求和列名"}，先分组求和再降序排名。沿用刚才汇总时用 {"tool":"rank"}。
只分组求和用 {"tool":"sum","group":"分组列名","value":"求和列名"}。
查看结构用 {"tool":"inspect"}。可选file序号(默认最后)，sheet表名，header表头行号。序号从1起。列名照抄用户原文，未知省略。
普通聊天用 {"tool":"final","arg":"直接回答"}。'''

# Only this constant executes. The selected file and the JSON parameters have fixed,
# distinct names in the employee runtime, independent of any user-controlled path.
_JOB = r'''python3 -B - <<'PY'
import json, re, sys, unicodedata
from decimal import Decimal
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

p = json.load(open('plan.json', encoding='utf8'))
book = load_workbook('source.xlsx', keep_links=False)

def stop(message):
    print(message[:420])
    sys.exit(2)

def norm(x):
    return unicodedata.normalize('NFKC',str(x or '')).strip().casefold()

def column(names, key):
    if type(key) is int:
        return key-1 if 1 <= key <= len(names) else None
    matches = [i for i,n in enumerate(names) if norm(n)==norm(key) and norm(n)]
    if not matches and re.fullmatch('[A-Z]{1,3}',key):
        matches = [i for i in range(len(names)) if get_column_letter(i+1)==key]
    return matches[0] if len(matches)==1 else None

sheets = book.worksheets
if 'sheet' in p:
    sheets = [s for i,s in enumerate(sheets,1) if p['sheet']==i or norm(s.title)==norm(p['sheet'])]
    if len(sheets)!=1: stop('请指定工作表：'+'、'.join(book.sheetnames))
if p['tool']=='inspect':
    for s in sheets[:10]:
        print(s.title[:30], s.max_row, '行', s.max_column, '列')
    sys.exit()
if p['reuse']:
    # Generated reports are appended; an input can already own the name 汇总.
    sheets = [book.worksheets[-1]]
    p.update(header=1, group=1, value=2)

choices = []
preview = []
for s in sheets:
    if s.max_column*s.max_row > 1000000: stop('工作表范围过大，请拆分。')
    start = p.get('header',1)
    end = min(s.max_row,p.get('header',30))
    if start>end: continue
    for row, names in enumerate(s.iter_rows(min_row=start,max_row=end,values_only=True),start):
        if sum(x is not None for x in names)<2: continue
        if len(preview)<5: preview.append(s.title+'：'+'、'.join(str(n)[:30] for n in names[:12] if n is not None))
        if 'group' not in p or 'value' not in p:
            if not all(isinstance(x,str) and x.strip() for x in names) or len(names)!=2: continue
            if row>=s.max_row: continue
            sample = next(s.iter_rows(min_row=row+1,max_row=row+1,values_only=True))
            nums = [i for i,x in enumerate(sample) if type(x) in (int,float)]
            if len(nums)!=1: continue
            v = nums[0] if 'value' not in p else column(names,p['value'])
            g = 1-nums[0] if 'group' not in p else column(names,p['group'])
        else:
            g,v = column(names,p['group']),column(names,p['value'])
        if g is None or v is None or g==v: continue
        choices.append((s,row,names,g,v))
        break
if len(choices)!=1: stop('请明确工作表、分组列和求和列。'+'；'.join(preview))
s,row,names,g,v = choices[0]
totals = {}
for cells in s.iter_rows(min_row=row+1):
    group, amount = cells[g],cells[v]
    if group.value is None and amount.value is None: continue
    if group.data_type in ('f','e') or amount.data_type in ('f','e'):
        stop('选中列含公式或错误，请先粘贴为值。')
    label = str(group.value).strip() if group.value is not None else ''
    text = unicodedata.normalize('NFKC',str(amount.value)).strip()
    if not label or not re.fullmatch(r'[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?',text):
        stop('请检查第%d行的分组或数值。'%amount.row)
    totals[label] = totals.get(label,Decimal(0))+Decimal(text.replace(',',''))
if not totals: stop('没有可汇总的数据行。')
rank = p['tool']=='rank'
report = book.create_sheet('排名' if rank else '汇总')
def put(row_number,values):
    for j,value in enumerate(values,1):
        c = report.cell(row_number,j,value)
        if isinstance(c.value,str): c.data_type='s'
put(1,(['排名'] if rank else [])+[str(names[g]),str(names[v])])
items = sorted(totals.items(),key=lambda x:x[1],reverse=True) if rank else list(totals.items())
for i,(label,total) in enumerate(items,1):
    if i==1 or total!=items[i-2][1]: place=i
    put(i+1,([place] if rank else [])+[label,total])
report.freeze_panes='A2'
report.auto_filter.ref=report.dimensions
for key in ('A','B','C'): report.column_dimensions[key].width=22
book.save('result.xlsx')
print(('已追加排名表' if rank else '已生成汇总表')+'「'+report.title+'」：按'+str(names[g])[:30]+'汇总'+str(names[v])[:30]+'，共%d组，合计%s。'%(len(items),sum(totals.values())))
print('；'.join(k[:18]+'：'+str(v) for k,v in items[:8])[:240])
PY'''


def _prompt(question, inputs, online):
    # The online adapter pins the exact agent policy and caps the user row at 800 bytes.
    aliases = {}
    for i, name in enumerate(inputs,1):
        leaf = PurePosixPath(name).name
        original = re.sub(r'^in_[0-9a-f]{14}_','',leaf)
        for text in (name,leaf,original):
            aliases[text] = f'文件{i}'
    for text in sorted(aliases,key=len,reverse=True):
        question = re.sub(re.escape(text),lambda _: aliases[text],question,flags=re.I)
    if online:
        policy = POLICY
        question = ('请使用final工具，arg字符串内只写本次XLSX动作JSON。'+_RULES+'\n用户：'+question)
        if len(question.encode())>800:
            return None
    else:
        policy = _RULES
    return [dict(role='system',content=policy),dict(role='user',content=question)]


def _action(raw):
    def parse(text):
        obj = json.loads(re.sub(r'^```(?:json)?\s*|\s*```$','',text.strip()))
        if type(obj) is not dict: raise ValueError('ACTION')
        return obj
    plan = parse(raw)
    if plan.get('tool')=='final' and isinstance(plan.get('arg'),str):
        if plan['arg'].strip().startswith(('{','```')): plan = parse(plan['arg'])
    if plan.get('tool')=='final' and type(plan.get('arg')) is str and plan['arg'].strip():
        return plan['arg'][:900]
    if plan.get('tool') not in ('inspect','sum','rank') or plan.keys()-{'tool','file','sheet','header','group','value'}:
        raise ValueError('ACTION')
    for key,value in plan.items():
        if type(value) is int and 1<=value<=1048576: continue
        if key in ('file','header') or type(value) is not str or not 0<len(value.strip())<=128:
            raise ValueError('SELECTOR')
    return plan


def run(host,epoch,mid,rows,inputs):
    def check():
        with host.lock: host._check(epoch)
    check()
    prompt = _prompt(rows[-1]['content'],inputs,host.profile['model']=='online')
    if not prompt: return '请精简指令，只提供需要的工作表和列名。',None,None
    raw = host.bridge.infer(mid,prompt,step=0)
    check()
    try:
        plan = _action(raw)
    except (ValueError,RecursionError):
        return '未识别文件操作，请指定工作表、分组列和求和列。',None,None
    if isinstance(plan,str): return plan,None,None
    # An explicit pair of literal selectors outranks a paraphrase from the model.
    question=rows[-1]['content']
    literal=re.search(r'按([^，。；、\s]{1,48}?)汇总([^，。；、\s]{1,48}?)(?=并|然后|，|。|；|$)',question)
    if literal and plan['tool'] in ('sum','rank'):
        plan.update(group=literal[1],value=literal[2])
        if '降序排名' in question and '不' not in question:plan['tool']='rank'
    index = plan.pop('file',len(inputs))
    if not 1<=index<=len(inputs): return '请确认附件序号。',None,None
    source = inputs[index-1]
    if not source.lower().endswith('.xlsx'): return '请提供 XLSX 文件。',None,None
    plan['reuse'] = bool(plan['tool']=='rank' and not {'sheet','group','value','header'}.intersection(plan)
                         and re.fullmatch(r'sum_[0-9a-f]{16}\.xlsx',source))
    w = host.workspace
    host.bridge.audit(mid,0,'xlsx','started')
    def failed(msg):
        check()
        host.bridge.audit(mid,0,'xlsx','failed')
        return msg,'xlsx',None
    try:
        check()
        if not hasattr(w,'runtime'): return failed('员工运行环境未就绪。')
        files = {'source.xlsx':base64.b64encode(w.read(source)).decode(),
                 'plan.json':base64.b64encode(json.dumps(plan).encode()).decode()}
        rc,log,out = w.runtime.run(_JOB,files)
        check()
        answer = ''.join(c for c in log if c.isprintable() or c=='\n').strip()[:900]
        if rc==2 and answer: return failed(answer)
        if rc or not answer: return failed('无法处理此工作簿，请检查格式、大小和数据。')
        path = None
        if plan['tool']!='inspect':
            data = base64.b64decode(out.get('result.xlsx',''),validate=True)
            if not 0<len(data)<=2*1024*1024: return failed('未生成有效文件或结果超过 2 MB。')
            path = plan['tool']+'_'+secrets.token_hex(8)+'.xlsx'
            with host.lock:
                host._check(epoch)
                w.write(path,data)
        host.bridge.audit(mid,0,'xlsx','ok')
        return answer,'xlsx',path
    except (OSError,ValueError,subprocess.TimeoutExpired):
        return failed('文件处理未完成，请检查附件和员工运行环境。')
