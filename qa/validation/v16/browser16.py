import os,secrets,subprocess,sys
from pathlib import Path
root=Path(__file__).resolve().parents[3]
project='org16qa'+secrets.token_hex(7)
env=dict(os.environ,DE_LOCAL_MODELS='qwen2.5:1.5b,qwen3:4b',DE_INTERNAL_TOKEN=secrets.token_hex(32),DE_BOOTSTRAP_TOKEN=secrets.token_hex(32))
def compose(*args,stdin=None):
    subprocess.run(['docker','compose','-p',project,'-f','deploy/enterprise16/compose.yaml',*args],input=stdin,text=True,env=env,cwd=root,check=True,timeout=145)
sys.path.insert(0,str(root/'de-server/sales'))
import sales_model
from playwright.sync_api import sync_playwright, expect

def url(service):
    out=subprocess.check_output(['docker','compose','-p',project,'-f','deploy/enterprise16/compose.yaml','port',service,'8080'],env=env,cwd=root,text=True).strip()
    assert out.startswith('127.0.0.1:')
    return 'http://'+out

source_project=project
backup='de16backup-'+secrets.token_hex(9)

def exercise(browser):
    global project
    admin=url('server');im=url('member');p=browser.new_page();errors=[]
    p.on('pageerror',lambda e:errors.append(str(e)))
    p.set_default_timeout(12000)
    def click(name):p.get_by_role('button',name=name,exact=True).click()
    def fill(name,value):p.get_by_label(name,exact=True).fill(value)
    def login(token):
        assert p.goto(admin).ok
        fill('管理凭证',token);click('登录')
    def credential():
        field=p.locator('#issued');field.wait_for();value=field.input_value();assert len(value)>30
        click('已保存');return value
    login(env['DE_BOOTSTRAP_TOKEN']);fill('企业名称','海川自动化');fill('管理员姓名','陈工');click('开通企业')
    key=credential();login(key);fill('部门名称','市场部');click('新增部门')
    p.locator('[name=department] option').first.wait_for(state='attached')
    fill('成员姓名','周经理');click('添加成员');member=credential()
    for name,role in [('小林','销售'),('小夏','财务')]:
        fill('员工姓名',name);fill('岗位',role)
        if name=='小林':
            p.get_by_text('固定成本预算（可选）').click()
            fill('每次成本（分）','7');fill('累计预算（分）','80')
            p.get_by_text('Token 核算单价（可选）').click()
            fill('输入单价（分/百万 Token）','125');fill('输出单价（分/百万 Token）','450')
        chosen='qwen3:4b' if name=='小夏' else 'qwen2.5:1.5b'
        p.locator('[name=modelName]').select_option(chosen);click('确认入职')
        p.locator('article').filter(has_text=name).get_by_text('Ollama · '+chosen).wait_for(timeout=35000)
        p.locator('article').filter(has_text=name).get_by_text('运行中').wait_for(timeout=45000)
    login(key);expect(p.locator('article')).to_have_count(2)
    for width in [375,1280]:
        p.set_viewport_size(dict(width=width,height=900));assert p.evaluate('document.documentElement.scrollWidth <= innerWidth')
    p.screenshot(path=str(Path(__file__).with_name('admin16.png')),full_page=True)
    print('PASS browser onboarding and readback',flush=True)
    m=browser.new_page();m.on('pageerror',lambda e:errors.append(str(e)))
    compose('stop','server');assert m.goto(im).ok
    m.get_by_placeholder('成员登录令牌').fill(member);m.get_by_role('button',name='登录').click()
    m.locator('#room option').nth(2).wait_for(state='attached');lin=m.locator('#room option').filter(has_text='小林').get_attribute('value')
    for room,text in [(lin,'你好，请用一句话介绍自己。'),('','@小林 请介绍一下你的岗位。')]:
        m.select_option('#room',room);m.get_by_placeholder('消息').fill(text)
        with m.expect_response('**/member/send') as response:m.get_by_role('button',name='发送').click()
        mid=response.value.json()['id']
        reply=m.locator(f'article[data-quote="{mid}"][data-author="{lin}"]');reply.wait_for(timeout=85000)
        assert reply.inner_text().strip();print('PASS quoted reply',mid,flush=True)
    xia=m.locator('#room option').filter(has_text='小夏').get_attribute('value')
    m.get_by_placeholder('消息').fill('@小林 请介绍销售工作；@小夏 请介绍财务工作')
    with m.expect_response('**/member/send') as response:m.get_by_role('button',name='发送').click()
    joint=response.value.json()['id']
    for who in [lin,xia]:
        try:m.locator(f'article[data-quote="{joint}"][data-author="{who}"]').wait_for(timeout=80000)
        except Exception:
            for service in ('worker1','worker2'):
                compose('exec','-T',service,'python3','-c',"import os,urllib.request as u,json;r=u.Request('http://127.0.0.1:8080/state',b'{}',{'Content-Type':'application/json','Authorization':'Bearer '+os.environ['DE_INTERNAL_TOKEN']});s=json.load(u.urlopen(r));print({k:s.get(k) for k in ('modelName','lastModel','status','used','errorCode')})")
            raise
    print('PASS joint',joint,flush=True)
    m.select_option('#room',lin)
    m.locator('#attachment').set_input_files(dict(name='交接.txt',mimeType='text/plain',buffer='本批订单编号为 WT7291。'.encode()))
    m.get_by_placeholder('消息').fill('请从附件提取订单编号，只回复编号。')
    with m.expect_response('**/member/send') as response:m.get_by_role('button',name='发送').click()
    note=response.value.json()['id']
    result=m.locator(f'article[data-quote="{note}"][data-author="{lin}"]');result.wait_for(timeout=70000)
    print('TXT',result.inner_text(),flush=True);assert 'WT7291' in result.inner_text()
    m.select_option('#room',lin)
    raw='客户,金额\n甲,102.01\n乙,22.09\n'.encode()
    m.locator('#attachment').set_input_files(dict(name='订单.csv',mimeType='text/csv',buffer=raw))
    m.get_by_placeholder('消息').fill('请汇总金额')
    with m.expect_response('**/member/send') as response:m.get_by_role('button',name='发送').click()
    mid=response.value.json()['id']
    reply=m.locator(f'article[data-quote="{mid}"][data-author="{lin}"]');reply.wait_for(timeout=45000)
    print('CSV',reply.inner_text(),flush=True);assert '金额合计：124.10' in reply.inner_text()
    compose('exec','-T','worker1','python3','-c',f"from pathlib import Path; assert Path('/data/employee/files/{mid}.csv').read_bytes()=={raw!r}")
    compose('exec','-T','worker2','python3','-c',"from pathlib import Path; assert not list(Path('/data/employee/files').iterdir())")
    from io import BytesIO
    from openpyxl import Workbook,load_workbook
    import hashlib
    book=Workbook();buf=BytesIO()
    for rec in [('区域','金额'),('西区',10.01),('东区',5),('西区',2.09)]:book.active.append(rec)
    book.save(buf)
    m.locator('#attachment').set_input_files(dict(name='订单.xlsx',mimeType='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',buffer=buf.getvalue()))
    m.get_by_placeholder('消息').fill('请按区域汇总金额，降序排名并回传Excel')
    with m.expect_response('**/member/send') as response:m.get_by_role('button',name='发送').click()
    xmid=response.value.json()['id']
    quoted=m.locator(f'article[data-quote="{xmid}"][data-author="{lin}"]')
    quoted.first.wait_for(timeout=40000);print('report',quoted.all_inner_texts(),flush=True)
    with m.expect_download(timeout=15000) as receipt:quoted.get_by_role('button',name='汇总.xlsx').click(timeout=12000)
    data=receipt.value.path().read_bytes();rows=list(load_workbook(BytesIO(data)).active.values)
    assert rows==[('区域','金额','排名'),('西区',12.1,1),('东区',5,2)],rows
    sha=hashlib.sha256(data).hexdigest()
    compose('exec','-T','worker1','python3','-c',f"import hashlib,pathlib;assert hashlib.sha256(pathlib.Path('/data/employee/files/{xmid}-report.xlsx').read_bytes()).hexdigest()=='{sha}'")
    compose('exec','-T','worker2','python3','-c',"from pathlib import Path;assert not list(Path('/data/employee/files').iterdir())")
    print('PASS Excel',xmid,sha,rows,flush=True)
    compose('restart','worker1');compose('up','-d','--wait','--wait-timeout','90','--no-deps','worker1')
    def follow(employee,question):
        m.select_option('#room',employee);m.get_by_placeholder('消息').fill(question)
        assert m.get_by_placeholder('消息').input_value()==question
        with m.expect_response('**/member/send') as response:m.get_by_role('button',name='发送').click()
        origin=response.value.json()['id']
        answers=m.locator(f'article[data-quote="{origin}"][data-author="{employee}"]')
        answers.first.wait_for(timeout=78000);print('follow',origin,answers.all_inner_texts(),flush=True)
        return answers
    assert '请指定' in follow(xia,'请从交接.txt里查出订单编号').first.inner_text()
    assert 'WT7291' in follow(lin,'请阅读交接.txt，告诉我订单编号').first.inner_text()
    assert '124.10' in follow(lin,'请对订单.csv的数值列求和').first.inner_text()
    second=follow(lin,'请用订单.xlsx按区域汇总金额，改为升序排名并回传Excel')
    with m.expect_download(timeout=15000) as redownload:second.get_by_role('button',name='汇总.xlsx').click(timeout=12000)
    values=list(load_workbook(BytesIO(redownload.value.path().read_bytes())).active.values)
    assert values==[('区域','金额','排名'),('东区',5,1),('西区',12.1,2)],values
    print('PASS persisted file tasks',values,flush=True)
    def download_doc(reply,name):
        with m.expect_download(timeout=15000) as doc:reply.get_by_role('button',name=name,exact=True).click(timeout=12000)
        assert doc.value.suggested_filename==name
        return doc.value.path().read_bytes().decode('utf8')
    first=follow(lin,'请新建「跟进.md」，内容：# 今日跟进\n核对订单 WT7291')
    v1=download_doc(first,'跟进.md');assert v1=='# 今日跟进\n核对订单 WT7291'
    first.get_by_text('已保存并回传「跟进.md」第1版。').wait_for()
    compose('restart','worker1');compose('up','-d','--wait','--wait-timeout','90','--no-deps','worker1')
    revised=follow(lin,'请在「跟进.md」末尾追加：周五回访')
    v2=download_doc(revised,'跟进.md');assert v2==v1+'\n周五回访'
    assert download_doc(first,'跟进.md')==v1
    assert '请指定' in follow(xia,'请读跟进.md中的订单编号').first.inner_text()
    draft=follow(lin,'请起草「提醒.txt」，要求：写一条简短的中文会议提醒，提醒大家周五下午两点参加会议，正文必须包含“周五”和“会议”。')
    note=download_doc(draft,'提醒.txt');assert '会议' in note and '周五' in note,note
    print('PASS versioned MD, restart, old bytes, isolation, generated TXT',len(note),flush=True)
    source=follow(lin,'新建「反馈.txt」，内容：缺料\n延期\n缺料\n待检\n延期\n缺料')
    assert download_doc(source,'反馈.txt').count('缺料')==3
    assert '请指定' in follow(xia,'请按行统计反馈.txt的频次，取前2名发给我').first.inner_text()
    ranking=follow(lin,'请按行统计反馈.txt的出现频次，取前2名生成排行发给我')
    ranked=download_doc(ranking,'频次排行.txt')
    assert ranked=='次数\t内容\n3\t缺料\n2\t延期\n',ranked
    print('PASS Bash frequency',repr(ranked),flush=True)
    source2=follow(xia,'新建「名单.txt」，内容：B42\nB42\nC33\nA12')
    assert download_doc(source2,'名单.txt')=='B42\nB42\nC33\nA12'
    assert '未找到' in follow(lin,'搜索工作区「B42」').first.inner_text()
    found=follow(lin,'搜索工作区「WT7291」').first.inner_text()
    assert '交接.txt:1' in found and '跟进.md:2' in found,found
    pipeline=follow(xia,'请在工作区查找「B42」并把整份文件先去重再降序，取前2行发给我')
    processed=download_doc(pipeline,'处理结果.txt')
    assert processed=='C33\nB42\n',processed
    assert '名单.txt:1' in ''.join(pipeline.all_inner_texts())
    ambiguous=follow(xia,'请在工作区查找「B42」并把整份文件去重后升序发给我')
    found=ambiguous.first.inner_text()
    assert '名单.txt:1' in found and '处理结果.txt:2' in found and not ambiguous.locator('button').count(),found
    print('PASS discovery, isolation, planned Bash and ambiguity',repr(processed),flush=True)
    missing=follow(lin,'请用订单.csv和缺失.md生成交接简报发给我')
    assert '请指定' in missing.first.inner_text() and not missing.locator('button').count()
    combined=follow(lin,'把订单.csv的金额合计和跟进.md的待办整理成交接简报发给我')
    brief=download_doc(combined,'交接简报.md')
    for fact in ('订单.csv','金额合计：124.10','跟进.md','核对订单 WT7291','周五回访'):assert fact in brief,brief
    print('PASS two-source brief',hashlib.sha256(brief.encode()).hexdigest(),flush=True)
    assert 'COST_LIMIT' in follow(lin,'请介绍你的工作').first.inner_text()
    print('PASS offline cost fence',flush=True)
    compose('up','-d','--wait','--wait-timeout','90','server');admin=url('server');login(key);p.once('dialog',lambda dialog:dialog.accept())
    row=p.locator('article').filter(has_text='小林')
    row.get_by_role('button',name='撤销模型授权').click();row.get_by_text('模型已撤权').wait_for()
    assert not row.get_by_role('button',name='恢复').count()
    if '--cold' in sys.argv:
        sys.path.insert(0,str(root/'deploy/enterprise16'))
        from cold16 import transfer
        def usage():
            with p.expect_response('**/api/inspect') as r:row.get_by_role('button',name='查询用量').click()
            observed=r.value.json()
            assert (observed['unitFen'],observed['budgetFen'],observed['reservedFen'],observed['used'])==(7,80,77,11),observed
            row.get_by_text('预占 77 / 80 分',exact=False).wait_for()
            print('PASS budget UI: 77/80 fen; 11 calls')
            tokens=observed['tokens']
            a,b=tokens['input'],tokens['output']
            assert a>0 and b>0 and tokens['missing']==0,tokens
            row.get_by_text(f'Token 输入 {a} / 输出 {b}（缺回执 0 次）',exact=False).wait_for()
            print('PASS token UI',tokens,flush=True)
            from decimal import Decimal
            amount=f'{(a*Decimal("1.25")+b*Decimal("4.50"))/1000000:.8f}'
            price=observed['tokenPrice']
            assert price==dict(inputRate=125,outputRate=450,knownYuan=amount,complete=True),price
            row.get_by_text(f'Token 估算 {amount} 元',exact=False).wait_for()
            print('PASS priced UI',price,flush=True)
            return observed['used'],tokens,price
        before=usage();assert before[0]>0
        try:transfer('pack',project,backup)
        except ValueError as e:assert str(e)=='ACTIVE_VOLUME'
        else:raise AssertionError('accepted live snapshot')
        m.goto('about:blank');p.goto('about:blank')
        compose('stop');transfer('pack',project,backup)
        project='org16qa'+secrets.token_hex(7)
        compose('create');transfer('restore',project,backup)
        compose('up','-d','--wait','--wait-timeout','120')
        admin=url('server');login(key);row.get_by_text('模型已撤权').wait_for()
        assert usage()==before
        assert m.goto(url('member')).ok
        m.get_by_placeholder('成员登录令牌').fill(member);m.get_by_role('button',name='登录').click()
        m.select_option('#room',lin)
        with m.expect_download(timeout=15000) as receipt:quoted.get_by_role('button',name='汇总.xlsx').click(timeout=12000)
        assert hashlib.sha256(receipt.value.path().read_bytes()).hexdigest()==sha
        assert download_doc(combined,'交接简报.md')==brief
        assert download_doc(ranking,'频次排行.txt')==ranked
        assert pipeline.count()==0
        m.select_option('#room',xia)
        assert download_doc(pipeline,'处理结果.txt')==processed
        assert '处理结果.txt:2' in follow(xia,'搜索工作区「B42」').first.inner_text()
        print('PASS restored brief, Bash output bytes and discovery')
        compose('exec','-T','worker1','python3','-c',f"import hashlib,pathlib;assert hashlib.sha256(pathlib.Path('/data/employee/files/{xmid}-report.xlsx').read_bytes()).hexdigest()=='{sha}'")
        print('PASS cold recovery login, grant, budget, IM download, workspace',before,sha,flush=True)
    row.get_by_role('button',name='重新授权模型').click();row.get_by_role('button',name='恢复').click()
    row.get_by_text('运行中').wait_for();print('PASS model revoke, grant and explicit resume')
    assert 'COST_LIMIT' in follow(lin,'请再介绍一下自己').first.inner_text()
    row.get_by_role('button',name='离职').click();row.get_by_text('已离职').wait_for(timeout=35000)
    login(key);row.get_by_text('已离职').wait_for();p.locator('article').filter(has_text='小夏').get_by_text('运行中').wait_for()
    compose('restart','worker1')
    compose('up','-d','--wait','--wait-timeout','85','worker1')
    compose('exec','-T','worker1','python3','-c',"from pathlib import Path;import json; assert not Path('/data/employee').exists();c=json.loads(Path('/data/control.json').read_text());assert c['status']=='retired' and 'boot' not in c")
    compose('exec','-T','worker2','python3','-c',"from pathlib import Path;assert Path('/data/employee/requests.sqlite').is_file()")
    m.select_option('#room',xia);m.get_by_placeholder('消息').fill('请介绍你的岗位')
    with m.expect_response('**/member/send') as response:m.get_by_role('button',name='发送').click()
    mid=response.value.json()['id'];m.locator(f'article[data-quote="{mid}"][data-author="{xia}"]').wait_for(timeout=70000)
    assert not errors,errors;print('PASS retirement workspace, restart and sibling reply')

with sales_model.local() as model, sync_playwright() as pw:
    env.update(DE_MODEL_URL='http://host.docker.internal:'+str(model.port),DE_SERVER_PORT='0',DE_MEMBER_PORT='0')
    browser=pw.chromium.launch(channel='chrome',headless=True)
    try:
        compose('up','-d','--wait','--wait-timeout','110');exercise(browser)
    finally:
        browser.close()
        if project!=source_project:
            compose('down','-v')
            for args in (['ps','-aq'],['volume','ls','-q'],['network','ls','-q']):
                assert not subprocess.check_output(['docker',*args,'--filter','label=com.docker.compose.project='+project]).strip()
            print('cleanup verified',project);project=source_project
        if backup in subprocess.check_output(['docker','volume','ls','-q','--filter','label=de16.source='+source_project],text=True).splitlines():
            subprocess.check_call(['docker','volume','rm',backup])
            assert backup not in subprocess.check_output(['docker','volume','ls','-q'],text=True).splitlines()
        compose('down','-v')
        for cmd in (['ps','-aq'],['volume','ls','-q'],['network','ls','-q']):
            assert not subprocess.check_output(['docker',*cmd,'--filter','label=com.docker.compose.project='+project]).strip()
        print('cleanup verified',project)
