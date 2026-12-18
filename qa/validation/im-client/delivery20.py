"""Audit the isolated employee, not the model's claim of completion."""
import base64,hashlib,json,time,os

def check_delivery(t,p,server,endpoint,headers,employee,mid,marker,frames,log):
    end=time.monotonic()+105
    while time.monotonic()<end and frames.count('message.new')<3:
        p.wait_for_timeout(300)
    result=p.request.get(endpoint,headers=headers);assert result.ok,result.status
    rows=result.json();log('proof capture',frames[:14],[(x['sequence'],x['authorId']==employee) for x in rows])
    if len(rows)<3:
        state=t.api('inspect',tenantId=t.tenant,id=employee)
        log('proof runtime',state.get('status'),state.get('errorCode'))
        rows=p.request.get(endpoint,headers=headers).json()
    replies=[m for m in rows if m['authorId']==employee]
    log('proof messages',[(x['id'], x.get('quotedMessageId')==mid, len(x.get('attachments') or []),x.get('body','')[:65]) for x in replies])
    probe="""import sqlite3,sys,hashlib,pathlib,json
mid=sys.argv[1]
db=sqlite3.connect('file:/data/employee/requests.sqlite?mode=ro',uri=True)
p=pathlib.Path('/data/employee/files/result.txt')
print(json.dumps(dict(file=hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None,tools=db.execute('SELECT tool,status FROM events WHERE origin=? ORDER BY step',(mid,)).fetchall(),usage=db.execute('SELECT count(*),count(r.mid),sum(incoming),sum(outgoing) FROM claims c LEFT JOIN receipts16 r USING(mid) WHERE c.mid=? OR c.mid LIKE ?', (mid,mid+':%')).fetchone(),inbox=db.execute('select count(*) from direct_inbox').fetchone()[0])))"""
    audit=json.loads(t.docker('exec',t.ids['worker1'],'python3','-IB','-c',probe,mid));log('proof ledger',audit)
    expected=hashlib.sha256(marker.encode()).hexdigest()
    assert audit['file']==expected,'workspace bytes'
    assert audit['inbox']==1 and audit['tools'].count(['write','called'])==1,'tool audit'
    attempts,receipts,inc,out=audit['usage'];assert attempts==receipts and attempts>=2 and inc>0 and out>0
    assert len(rows)==3 and len(replies)==2 and all(x.get('quotedMessageId')==mid for x in replies)
    file,=[x for x in replies if x.get('attachments')]
    assert file['attachments'][0]['name']=='result.txt'
    response=p.request.post(server+'/member/download',headers=headers,data=dict(employee=employee,mid=file['id'],index=0));assert response.ok,response.status
    assert base64.b64decode(response.json()['data'],validate=True)==marker.encode()
    row=p.locator('[data-msg-id="'+file['id']+'"]');row.wait_for();assert 'result.txt' in row.inner_text()
    target=endpoint+'/'+file['id']+'/files/0'
    assert p.request.get(target).status==401
    assert p.request.get(target,headers={**headers,'X-Company-Id':'wrong'}).status==403
    if os.environ.get('DE_IM_UPLOAD')=='1':
        source=('订单号：'+marker).encode()
        original=p.request.get(endpoint+'/'+mid+'/files/0',headers=headers);assert original.ok
        assert base64.b64decode(original.json()['data'],validate=True)==source
        assert ['read','called'] in audit['tools'] and attempts>=3
        digest=t.docker('exec',t.ids['worker1'],'python3','-IB','-c',"import sqlite3,sys;print(sqlite3.connect('file:/data/employee/requests.sqlite?mode=ro',uri=True).execute('select sha from received16 where stored=?',(sys.argv[1],)).fetchone()[0])",mid+'.txt')
        assert digest==hashlib.sha256(source).hexdigest()
        source_row=p.locator('[data-msg-id="'+mid+'"]');source_row.get_by_text('预览',exact=True).click()
        assert source_row.locator('pre').inner_text()==source.decode()
        source_row.get_by_text('关闭预览').click()
        log('PASS source attachment bytes, employee read, preview',digest)
    else:assert p.request.get(endpoint+'/'+mid+'/files/0',headers=headers).status==404
    assert p.request.get(target[:-1]+'1',headers=headers).status==404
    with p.expect_download(timeout=15000) as download:
        row.get_by_role('button',name='下载 · result.txt').click()
    item=download.value
    assert item.suggested_filename=='result.txt' and item.path().read_bytes()==marker.encode()
    log('PASS authenticated UI download, wrong tenant, missing file, anonymous denied')
    log('PASS file bytes, quoted delivery, tool audit, usage',expected)
    if os.getenv('DE_IM_COPY')!='1':return
    rooms=p.request.get(server+'/api/conversations',headers=headers).json()
    dest=next(c for c in rooms if c['kind']=='direct' and employee not in c['members'])
    other=next(i for i in dest['members'] if i!=rows[0]['authorId'])
    target_url=server+'/api/conversations/'+dest['id']+'/messages'
    assert not p.request.get(target_url,headers=headers).json()
    forged={'body':'拒绝伪造','clientId':'invalid-copy','share':{'room':file['conversationId'],'mid':mid,'index':0}}
    assert p.request.post(target_url,headers=headers,data=forged).status==404
    row.get_by_text('转交副本',exact=True).click();section=row.locator('[aria-label="授权转交"]')
    section.get_by_text('取消',exact=True).click();assert not p.request.get(target_url,headers=headers).json()
    row.get_by_text('转交副本',exact=True).click()
    section.get_by_label('接收员工').select_option(dest['id'])
    section.get_by_label('处理要求').fill('先用 read 读取本条附件，再用 write 创建 checked.txt。将读取的原文完整保留，只在最前面添加三个 ASCII 字符 OK-。例如原文 ABC123，文件内容应为 OK-ABC123。禁止添加空格、引号、换行。完成后只回复 checked.txt。')
    with p.expect_response(lambda r:r.url==target_url and r.request.method=='POST') as ev:section.get_by_text('确认授权并转交').click()
    res=ev.value;assert res.ok,res.status
    payload=res.request.post_data_json;assert marker not in str(payload) and 'file' not in payload
    accepted=res.json()['id'];assert p.request.post(target_url,headers=headers,data=payload).json()['id']==accepted
    end=time.monotonic()+135
    while time.monotonic()<end:
        result=p.request.get(target_url,headers=headers).json()
        if len(result)>=3:break
        p.wait_for_timeout(650)
    proof=json.loads(t.docker('exec',t.compose('ps','-q','worker2'),'python3','-IB','-c',probe.replace('result.txt','checked.txt'),accepted))
    log('proof copy',accepted,len(result),proof)
    assert proof['inbox']==1 and [x[0] for x in proof['tools']]==['read','write']
    assert proof['usage'][0]==proof['usage'][1] and proof['usage'][0]>=3
    assert len(result)==3 and result[0]['id']==accepted
    assert result[0]['attachments'][0]['key']!=file['attachments'][0]['key']
    assert all(x['authorId']==other and x['quotedMessageId']==accepted for x in result[1:])
    data=p.request.get(target_url+'/'+accepted+'/files/0',headers=headers).json()['data']
    assert base64.b64decode(data,validate=True)==marker.encode()
    output=('OK-'+marker).encode()
    actual_file=next(x for x in result[1:] if x.get('attachments'))
    raw=base64.b64decode(p.request.get(target_url+'/'+actual_file['id']+'/files/0',headers=headers).json()['data'],validate=True)
    # Only this disposable fixture's generated marker and file-related fields.
    from resident_e2e import ROOT
    evidence={'id':accepted,'marker':marker,'expected':output.hex(),'download':raw.hex(),'workerHash':proof['file'],'tools':[]}
    assert len(raw)<=256 and t.project.startswith('resident16')
    for m in t.trace[-1]['messages']:
        if m.get('role')=='tool' and marker in str(m.get('content')):
            text=str(m['content']);pos=text.index(marker);evidence['tools'].append(['read',text[max(0,pos-22):pos+len(marker)+14]])
        for tool in m.get('tool_calls') or []:
            fn=tool['function'];args=json.loads(fn['arguments'])
            if fn['name']=='write' and args.get('file_path','').endswith('checked.txt'):
                evidence['tools'].append(['write',args.get('content','').encode().hex()[:512]])
    evidence['workerDownloadEqual']=hashlib.sha256(raw).hexdigest()==proof['file']
    (ROOT/'dist'/('trace-'+t.project+'.json')).write_text(json.dumps(evidence,ensure_ascii=False),encoding='utf8')
    log('proof trace',evidence)
    log('proof result format',len(raw),raw.startswith(b'OK-'),marker.encode() in raw,raw.endswith(b'\n'),raw==output)
    assert proof['file']==hashlib.sha256(output).hexdigest() and raw==output
    with p.expect_download() as saved:p.get_by_role('button',name='下载 · checked.txt').click()
    assert saved.value.path().read_bytes()==output
    log('PASS authorized copy, independent storage and new output',result[-1]['id'])
