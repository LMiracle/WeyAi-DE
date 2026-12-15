"""Sandboxed ordinary admin console actor. No mock HTTP, no stored grants."""
import json,os,re,socket,sys
from urllib.parse import urlsplit
from playwright.sync_api import expect,sync_playwright


def check(v,code):
    if not v:raise ValueError(code)


def run():
    stage='admission'
    try:
        check(__debug__ and os.getresuid()==(61132,)*3 and not os.getgroups() and {n for _,n in socket.if_nameindex()}=={'lo'} and not os.path.exists('/mnt'),'SCOPE')
        f=json.load(sys.stdin);org,emp,pin=f['org'],f['employee'],f['digest'];port=f['port']
        check(all(re.fullmatch('[A-Za-z0-9_.-]{1,80}',x) for x in (org,emp)) and re.fullmatch('[a-f0-9]{64}',pin) and type(port) is int and 0<port<65536,'BINDING')
        origin=f'http://127.0.0.1:{port}';detail=f'{origin}/api/tenants/{org}/employees/{emp}';partial=f['mode']=='partial'
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path='/opt/google/chrome/chrome',headless=True,chromium_sandbox=True,args=['--disable-background-networking','--disable-component-update','--disable-breakpad','--disable-crash-reporter','--no-proxy-server'])
            try:
                context=browser.new_context(service_workers='block');page=context.new_page();page.set_default_timeout(7000)
                page.goto('chrome://sandbox');expect(page.get_by_text('You are adequately sandboxed.',exact=True)).to_be_visible()
                posts=[];foreign=[]
                def watch(route):
                    q=route.request
                    if not q.url.startswith(origin+'/'):
                        foreign.append(1);route.abort();return
                    if q.method=='POST':posts.append(q.url)
                    route.continue_()
                context.route('**/*',watch)
                stage='login';page.goto(origin+'/#'+f.pop('grant'),wait_until='domcontentloaded');row=page.locator('#roster button').filter(has_text=' · '+emp)
                def open_detail():
                    with page.expect_response(lambda r:r.url==detail and r.ok) as reply:row.click()
                    return reply.value.json()
                stage='detail';record=open_detail();dep=record['departure']['deployment'];check(record['tenant']==org and dep['employee']==emp and dep['digest']==pin and record['departure']['state']=='eligible','WRONG_EMPLOYEE')
                check(urlsplit(page.url).fragment=='','SESSION_FRAGMENT')
                btn=page.locator('#retire'); facts=page.locator('#departureFacts');expect(facts).to_contain_text(dep['computer'])
                dialogs=[]
                def decide(dialog):
                    dialogs.append(dialog.message);accept=len(dialogs)==2 and all(str(x) in dialog.message for x in (emp,dep['host'],dep['instance'],dep['computer']))
                    if accept:dialog.accept()
                    else:dialog.dismiss()
                page.on('dialog',decide)
                stage='cancel';btn.click();check(len(dialogs)==1 and posts==[origin+'/api/session'],'CANCEL_WROTE')
                stage='confirm'
                with page.expect_response(lambda r:r.url==detail+'/retire' and r.request.method=='POST',timeout=55000) as resp:btn.click(timeout=55000)
                result=resp.value.json();check(resp.value.request.post_data_json=={'confirm':True,'deployment':dep} and result['deployment']==dep,'CONFIRM_BINDING')
                chk=page.locator('#departureChecks li');roster_label='离职待核对' if partial else '已离职'
                if partial:
                    check(resp.value.status==202 and result['state']=='pending_reconcile','NOT_PENDING');stage='pending_roster'
                    expect(row).to_contain_text(roster_label);expect(chk.filter(has_text='：已核实')).to_have_count(1)
                    expect(chk.filter(has_text='：未核实')).to_have_count(5);expect(btn).to_be_hidden();expect(page.locator('#imChat')).to_be_hidden()
                    stage='readonly_check'
                    with page.expect_response(lambda r:r.url==detail+'/retire-check' and r.request.method=='POST',timeout=55000) as again:page.locator('#retireCheck').click(timeout=55000)
                    result=again.value.json();check(again.value.status==200 and again.value.request.post_data_json=={'deployment':dep},'READBACK_BINDING')
                else:check(resp.value.status==200,'NATIVE_NOT_CONFIRMED')
                stage='terminal';check(result['state']=='departed' and result['deployment']==dep and len(result['checks'])==6 and all(v is True for v in result['checks'].values()),'PARTIAL_RECEIPT')
                expect(row).to_contain_text('已离职');expect(chk.filter(has_text='：已核实')).to_have_count(6)
                stage='reload_roster';page.reload(wait_until='domcontentloaded');expect(row).to_contain_text('已离职')
                stage='reload_detail';check(open_detail()['departure']==result,'COLD_READBACK')
                stage='reload_steps';expect(chk.filter(has_text='：已核实')).to_have_count(6)
                stage='reload_controls';check(page.locator('#fields').evaluate('(el)=>el.disabled'),'EDIT_NOT_LOCKED');expect(page.locator('#imChat')).to_be_hidden();expect(btn).to_be_hidden();expect(page.locator('#retireCheck')).to_be_hidden()
                ordered=[origin+'/api/session',detail+'/retire']+([detail+'/retire-check'] if partial else [])
                check(posts==ordered and len(dialogs)==2 and not foreign,'WRITE_COUNT')
                proof=dict(state=result['state'],digest=pin,checks=len(result['checks']),cancel_posts=0,retire_posts=1,status_posts=int(partial),reload=True,nonlocal_requests=0)
            finally:browser.close()
        print(json.dumps(proof));return 0
    except Exception as ex:
        code=str(ex) if type(ex) is ValueError and re.fullmatch('[A-Z_]{1,60}',str(ex)) else type(ex).__name__
        print(json.dumps(dict(stage=stage,error=code)));return 2
if __name__=='__main__':sys.exit(run())
