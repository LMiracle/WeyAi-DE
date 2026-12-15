"""Independent sender, two device subscribers, independent histories/SQL. No event injection path."""
from contextlib import ExitStack
from pathlib import Path
import json,os,re,select,sys,time,traceback
H=Path(__file__).resolve().parent;ROOT=H.parents[2];sys.path[:0]=[str(H),str(H.parent/'a02-web')];import worker as w,provider
IDS=('A-sales','A-finance');HUMAN='A-backup';PEER='A-peer'
CASES=(('dm','你好',IDS[0]),('mention','@A-finance 请核对本周退款。',IDS[1]),('vocative','财务，帮我核对本周退款。',IDS[1]),('human','@A-peer 请核对本周退款。',None),('statement','这份表是财务做的',None))
phase='scope';current=None

def mark(s):
    global phase
    phase=s;print('@phase '+s,flush=True)

def event_for(p,who,room,mid):
    end=time.monotonic()+65
    while end>time.monotonic():
        w.need(select.select([p.stdout],[],[],max(.01,end-time.monotonic()))[0],'OBS_TIMEOUT');line=p.stdout.readline(8193);w.need(0<len(line)<=8192,'WORKER_EXIT');v=json.loads(line)
        if v.get('event')=='stopped':
            code=v.get('code','');raise ValueError(code if re.fullmatch('[A-Z_0-9]{1,56}',code) else 'WORKER_STOPPED')
        w.need(v.get('event')=='observed' and v.get('employee')==who,'EVENT_KIND');
        if v['origin']!=mid:
            w.need(v.get('action')=='yield' and not v.get('calls') and not v.get('model_requests'),'UNEXPECTED_OTHER_ACTION');continue
        w.need(v['room']==room and v['source'] and 'token' not in v,'OBS_BINDING');return {k:v[k] for k in ('employee','room','origin','source','action','reply','calls','model_requests','sdk_exit','session')}
    raise ValueError('OBS_TIMEOUT')

def main(mode,nonce):
    global current
    assert mode in ('accept','preflight') and re.fullmatch('[a-f0-9]{16}',nonce) and __debug__;print('@namespace '+os.readlink('/proc/self/ns/mnt'),flush=True);cg='/system.slice/weyai-g01-'+nonce+'.scope';w.need(Path('/proc/self/cgroup').read_text().strip()=='0::'+cg and Path('/sys/fs/cgroup'+cg,'memory.swap.max').read_text().strip()=='0','SCOPE');mark('admission');w.preinstall();w.verify_sandbox()
    import publish
    publish.isolated();import g_seats;g_seats.preflight()
    if mode=='preflight':return dict(status='G01_WSL_SANDBOX_ONLY',host_package=w.DEB_SHA)
    import g_im,g_seats
    mark('install_runtime');release,body,pub=publish.deploy();w.need(w.publish_snapshot(release,body)==HUMAN and pub['apply_count']==1,'INSTALL_RUNTIME')
    report={'base_release':release,'base_target':body['target'],'runtime_archive':body['runtime_sha256'],'employee_archive':body['employee_sha256'],'cli':pub['cli_version'],'model':'scripted-loopback','devices':{},'configs':{},'formal_release':False};mark('native_im')
    with g_im.company() as im,ExitStack() as stack:
        report.update(group=im.group,dm=im.dm);creds={};proc={};logs={};ready={}
        for emp in IDS:creds[emp]=w.enrolled(im,{'host':'test-'+emp,'tenant':'A','employee':emp})
        for emp in IDS:
            cfg=dict(org='A',employee=emp,group=im.group,dm=im.dm if emp==IDS[0] else None,human=HUMAN,employees=[{'id':IDS[0],'aliases':['销售']},{'id':IDS[1],'aliases':['财务']}],instance='g01-'+emp);dev,tok=creds[emp];report['devices'][emp]=dev;report['configs'][emp]=cfg;port,logs[emp]=stack.enter_context(provider.peer(emp));mark('sales_seat' if emp==IDS[0] else 'finance_seat');proc[emp],ready[emp]=stack.enter_context(g_seats.running(emp,cfg,im.port,dev,tok,port));w.need(ready[emp]['employee']==emp and ready[emp]['computer']==dev,'READY_ID')
        report['seats']={emp:g_seats.inventory(report['configs'][emp]) for emp in IDS}
        w.need(len(set(report['devices'].values()))==2,'DEVICE_COLLISION');w.need(not im.sql(im.group) and not im.sql(im.dm),'ROOM_NOT_FRESH')
        for case,text,who in CASES:
            mark(case);room=im.dm if case=='dm' else im.group;before={e:len(logs[e]) for e in IDS};prev=im.sql(room);mid=im.post(HUMAN,room,text);current={'case':case,'origin':mid};rec=dict(case=case,room=room,text=text,origin=mid,devices={},providers={});audience=IDS[:1] if case=='dm' else IDS
            for e in audience:rec['devices'][e]=event_for(proc[e],e,room,mid)
            for e in IDS:rec['providers'][e]=logs[e][before[e]:]
            rows=im.sql(room);w.need(rows==im.view(HUMAN,room) and (case=='dm' or rows==im.view(PEER,room)),'MEMBER_SQL');w.need(rows[:len(prev)]==prev,'HISTORY_CHANGED');rec['sql_delta']=rows[len(prev):];print('@observation '+json.dumps(rec),flush=True)
            w.need(all(rec['devices'][e]['action']==('posted' if e==who else 'yield') for e in audience),'ROUTING');w.need(len(rows)-len(prev)==(2 if who else 1),'EXTRA_MESSAGE');w.need(all(proc[e].poll() is None for e in IDS),'PROCESS_LOST');current=None
        mark('readback');report.update(sql_group=im.sql(im.group),sql_dm=im.sql(im.dm),provider_logs=logs,member_views={HUMAN:im.view(HUMAN,im.group),PEER:im.view(PEER,im.group)},private_view=im.view(HUMAN,im.dm))
    return dict(status='G01_TWO_SEAT_EXECUTED',**report)

if __name__=='__main__':
    try:print('@result '+json.dumps(main(*sys.argv[1:]),ensure_ascii=True),flush=True)
    except Exception as e:
        s=str(e);code=s if re.fullmatch(r'[A-Z_0-9]{1,80}',s) else type(e).__name__;print('@error '+json.dumps(dict(stage=phase,code=code,case=current,sites=[Path(x.filename).name+':'+str(x.lineno) for x in traceback.extract_tb(e.__traceback__)[-6:]])),flush=True);sys.exit(2)
