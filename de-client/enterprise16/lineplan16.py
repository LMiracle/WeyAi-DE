"""Local text operations. Untrusted plans are data, never shell source."""
import itertools,json,re,subprocess

OPS={'去重':'awk \'!seen[$0]++\'','升序':'sort','降序':'sort -r','前几行':'head -n','后几行':'tail -n'}
PATTERN=re.compile(r'去重|升序|降序|[前后]\s*([0-9]+)\s*行')

def request(question):
    if not re.search('发给我|回传|导出|生成',question):return None
    matches=list(PATTERN.finditer(question))
    if not matches:return None
    if re.search('不要|不需要|取消|别|不去重|不排序|数值|拼音|按列|筛选|删除|替换|频次|重复次数|出现次数',question):return []
    steps=[]
    for m in matches:
        if m[1]:
            if len(m[1])>3 or not 1<=int(m[1])<=100:return []
            steps.append((m[0][0]+'几行',int(m[1])))
        else:steps.append((m[0],None))
    kinds=[{'升序':'排序','降序':'排序','前几行':'截取','后几行':'截取'}.get(k,k) for k,_ in steps]
    return steps if len(kinds)==len(set(kinds)) else []

def reference(lines,steps):
    for k,n in steps:
        if k=='去重':lines=list(dict.fromkeys(lines))
        elif k=='前几行':lines=lines[:n]
        elif k=='后几行':lines=lines[-n:]
        else:lines=sorted(lines,reverse=k=='降序')
    return lines

def execute(plan,lines):
    for k,n in plan:
        cmd='/opt/lines/busybox '+OPS[k]+(' '+str(n) if n else '')
        result=subprocess.run(['/opt/lines/bash','--noprofile','--norc','-ec','ulimit -t 2; ulimit -v 65536; exec '+cmd],
            cwd='/opt/lines',env={'LC_ALL':'C','PATH':'/opt/lines'},input=('\n'.join(lines)+'\n').encode(),
            capture_output=True,timeout=5)
        if result.returncode:raise ValueError('BASH_FAILED')
        lines=result.stdout.decode().splitlines()
    return lines

def run(host,epoch,mid,name,raw,question,steps,policy):
    target='处理结果.txt'
    if not steps or name==target:return '请使用另一份源文件，按执行顺序说明去重、升序或降序、取前或后 1 到 100 行。'
    if not re.fullmatch(r'm-[A-Za-z0-9_-]{1,126}',mid) or len(raw)>524288 or b'\0' in raw:raise ValueError('TEXT_INPUT')
    lines=[s.strip() for s in raw.decode('utf-8-sig').splitlines() if s.strip()]
    if not lines or len(lines)>20000 or any(len(s.encode())>512 for s in lines):raise ValueError('LINE_LIMIT')
    version=host.peer.document_version(target)
    expected=reference(lines,steps)
    plans={'→'.join(k for k,_ in p):list(p) for p in itertools.permutations(steps)}
    spec=policy+json.dumps(dict.fromkeys(sorted(plans),'按箭头依次执行'),ensure_ascii=False)+'\n请选择用户要求的处理顺序。'
    feedback=''
    for attempt in range(2):
        host._check(epoch)
        rows=[dict(role='system',content=spec),dict(role='user',content=question+feedback)]
        text=host.bridge.infer(mid,rows,step=attempt)
        try:decision=json.loads(text)
        except ValueError:decision=None
        action=decision.get('action') if type(decision) is dict and len(decision)==1 else None
        if type(action)!=str or action not in plans:
            host.bridge.audit(mid,attempt,'lineplan','invalid')
            feedback='\n计划格式无效，请只选择可用的 action。'
            continue
        host._check(epoch)
        host.bridge.audit(mid,attempt,action,'started')
        try:
            actual=execute(plans[action],lines)
            if plans[action]!=steps or actual!=expected:
                host.bridge.audit(mid,attempt,action,'mismatch')
                feedback='\n前次计划 '+action+' 未通过结果核对，请修正顺序。按原文依次执行：'+'，然后'.join(k for k,_ in steps)
                continue
            host._check(epoch)
            host.publish_document(epoch,mid,target,'\n'.join(actual)+'\n',version)
        except Exception:
            host.bridge.audit(mid,attempt,action,'failed');raise
        host.bridge.audit(mid,attempt,action,'done')
        return f'已执行 {action}，共 {len(actual)} 行，已回传「{target}」。'
    return '处理步骤未通过核对，未生成文件。请明确各步骤的先后顺序。'
