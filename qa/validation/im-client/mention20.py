"""Browser-only assignment, verified against message IDs and each worker ledger."""
import json,secrets,time

def check(t,p,server,rooms,employee,headers,log,second=None):
    team=next(c for c in rooms if c['kind']=='group' and employee in c['members'])
    endpoint=server+'/api/conversations/'+team['id']+'/messages'
    with p.expect_response(lambda r:r.url.startswith(endpoint) and r.request.method=='GET') as history:
        p.locator('aside').get_by_text(team['title'],exact=True).first.click()
    assert history.value.ok
    box=p.locator('.rich-input[contenteditable=true]').first
    def send():
        with p.expect_response(lambda r:r.url==endpoint and r.request.method=='POST') as sent:box.press('Enter')
        assert sent.value.ok
        return sent.value.json()['id'],sent.value.request.post_data_json['body']
    def read():
        r=p.request.get(endpoint,headers=headers);assert r.ok;return r.json()
    box.fill('会议记录：Lin 昨天提交了报告。')
    neutral,_=send();log('proof neutral',neutral)
    box.press_sequentially('@Lin',delay=100);box.press('Enter')
    box.locator('[data-mention-id="'+employee+'"]').wait_for(timeout=6000)
    marker='GR'+secrets.token_hex(3).upper()
    p.keyboard.insert_text('请原样重复以下字符串，不要解释或介绍自己：'+marker)
    mid,text=send();assert text.startswith('@'+employee+' ') and marker in text
    log('proof addressed',mid)
    until=time.monotonic()+75
    while time.monotonic()<until:
        rows=read();replies=[x for x in rows if x['authorId']==employee]
        if replies:break
        p.wait_for_timeout(500)
    log('proof replies',[(x['id'],x['quotedMessageId']==mid,marker in x['body']) for x in replies])
    assert len(rows)==3 and len(replies)==1 and replies[0]['quotedMessageId']==mid and marker in replies[0]['body']
    row=p.locator('[data-msg-id="'+replies[0]['id']+'"]');row.wait_for();assert marker in row.inner_text()
    probe="""import sqlite3,json,sys
db=sqlite3.connect('file:/data/employee/requests.sqlite?mode=ro',uri=True)
print(json.dumps([[db.execute('select count(*) from group_claims where origin=?',(m,)).fetchone()[0],db.execute('select count(*) from claims where mid=? or mid like ?',(m,m+':%')).fetchone()[0]] for m in sys.argv[1:]]))"""
    counts=json.loads(t.docker('exec',t.ids['worker1'],'python3','-IB','-c',probe,neutral,mid))
    log('proof counts',counts);assert counts[0]==[0,0] and counts[1][0]==1 and counts[1][1]>0
    log('PASS explicit mention vs plain name')
    if second is None:return
    other=t.compose('ps','-q','worker2')
    assert json.loads(t.docker('exec',other,'python3','-IB','-c',probe.replace('from group_claims where origin=?','from claims where mid=?'),neutral,mid))==[[0,0],[0,0]]
    tag='ZX'+secrets.token_hex(3).upper()
    box.click();p.keyboard.insert_text('接力：')
    for name,key,task in [('Lin',employee,'请只回复订单编号'+tag+'；'),('Xia',second,'提取前一位的订单编号，严格按格式回复：复核通过-编号。请将编号替换成实际值。')]:
        box.press_sequentially('@'+name,delay=100)
        p.locator('[data-de-mentions] button').filter(has_text='@'+key).first.click(timeout=4000)
        box.locator('[data-mention-id="'+key+'"]').wait_for(timeout=6000)
        p.keyboard.insert_text(task)
    origin,body=send();assert '@'+employee in body and '@'+second in body
    until=time.monotonic()+105
    while time.monotonic()<until:
        posts=[x for x in read() if x.get('quotedMessageId')==origin]
        if len(posts)>=2:break
        p.wait_for_timeout(600)
    log('proof relay',origin,[(x['id'],x['authorId']==employee,tag in x['body'],'复核通过' in x['body']) for x in posts])
    assert [x['authorId'] for x in posts]==[employee,second]
    for x in posts:
        row=p.locator('[data-msg-id="'+x['id']+'"]');row.wait_for();assert tag in row.inner_text() and tag in x['body']
    assert '复核通过' in posts[1]['body']
    for cid in [t.ids['worker1'],other]:
        ledger=json.loads(t.docker('exec',cid,'python3','-IB','-c',probe,origin))
        assert ledger==[[1,1]],ledger
    log('PASS native two-employee relay')

def stale(t,p,server,rooms,employee,headers,log,barrier,leaving,admin):
    room=next(c for c in rooms if c['kind']=='group' and employee in c['members'])
    assert leaving in room['members']
    url=server+'/api/conversations/'+room['id']+'/messages'
    p.locator('aside').get_by_text(room['title'],exact=True).first.click()
    box=p.locator('.rich-input[contenteditable=true]').first
    def send(tag):
        box.press_sequentially('@Lin',delay=100);box.press('Enter')
        box.locator('[data-mention-id="'+employee+'"]').wait_for()
        p.keyboard.insert_text('请原样重复以下字符串，不要解释或介绍自己：'+tag)
        with p.expect_response(lambda r:r.url==url and r.request.method=='POST') as ev:box.press('Enter')
        assert ev.value.ok;return ev.value.json()['id']
    marker='OLD'+secrets.token_hex(3).upper();barrier[0].set();origin=send(marker)
    try:
        assert barrier[1].wait(65),'model response not reached'
        assert admin('setMember',id=leaving,active=False)['sync']=='synced'
        current=next(x for x in p.request.get(server+'/api/conversations',headers=headers).json() if x['id']==room['id'])
        assert leaving not in current['members']
        log('proof roster changed with provider response held',origin)
    finally:barrier[2].set()
    check="""import json,sqlite3,sys
meta=json.load(open('/data/control.json'));db=sqlite3.connect('file:/data/employee/requests.sqlite?mode=ro',uri=True)
print(json.dumps([meta['status'],meta['cursor'],db.execute('SELECT count(*) FROM receipts16 WHERE mid=?',(sys.argv[1],)).fetchone()[0]]))"""
    end=time.monotonic()+30
    while time.monotonic()<end:
        status,cursor,count=json.loads(t.docker('exec',t.ids['worker1'],'python3','-IB','-c',check,origin))
        if status!='running' or (cursor>=1 and count==1):break
        p.wait_for_timeout(300)
    log('proof processing',status,cursor,count);assert status=='running' and cursor>=1 and count==1
    rows=p.request.get(url,headers=headers).json();assert len(rows)==1 and rows[0]['id']==origin
    fresh='NEW'+secrets.token_hex(3).upper();mid=send(fresh);end=time.monotonic()+60
    while time.monotonic()<end:
        rows=p.request.get(url,headers=headers).json()
        if len(rows)>=3:break
        p.wait_for_timeout(450)
    answers=[x for x in rows if x['authorId']==employee]
    assert len(answers)==1 and answers[0]['quotedMessageId']==mid and fresh in answers[0]['body'] and marker not in answers[0]['body']
    log('PASS old draft withheld, fresh reply',mid,answers[0]['id'])
