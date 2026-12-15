"""G-02: a human posts on native IM; neither device accepts injected events after boot."""
from contextlib import ExitStack
from pathlib import Path
import json,os,re,select,sys,time,traceback
H=Path(__file__).resolve().parent;sys.path[:0]=[str(H),str(H.parent/'g01'),str(H.parent/'a02-web')]
import worker as w, g_seats, g_im, provider, projection, publish
IDS=('A-sales','A-finance'); HUMAN='A-backup'; PEER='A-peer'
CASES=(('split','销售，请统计本周销售；财务，请核对本周退款。',('posted','posted')),('role','运营，请核对本周退款。',('clarified','yield')),('unclear','你们谁来核对本周退款？',('clarified','yield')),('chatter','大家辛苦了，周末愉快！',('yield','yield')),('after','财务，请核对本周退款。',('yield','posted')))
phase='scope'
def mark(name):
    global phase
    phase=name;print('@phase '+name,flush=True)
def next_event(p,who,room,deadline):
    w.need(select.select([p.stdout],[],[],max(0,deadline-time.monotonic()))[0],'OBS_TIMEOUT');b=p.stdout.readline(8193);w.need(0<len(b)<8193,'OBS_EXIT');ev=json.loads(b)
    w.need(ev.get('event')=='observed' and ev['employee']==who and ev['room']==room and ev['source'] in ('wake','history-catchup'),'OBS_BINDING')
    keys=('employee','room','origin','source','action','reply','calls','model_requests','sdk_exit','session')
    return {k:ev[k] for k in (keys+('invalidation',) if 'invalidation' in ev else keys)}
def main(mode,nonce):
    assert __debug__ and mode in ('accept','preflight') and re.fullmatch('[a-f0-9]{16}',nonce);print('@namespace '+os.readlink('/proc/self/ns/mnt'),flush=True);cg='/system.slice/weyai-g02-'+nonce+'.scope'
    w.need(Path('/proc/self/cgroup').read_text().strip()=='0::'+cg and Path('/sys/fs/cgroup'+cg,'memory.swap.max').read_text().strip()=='0','SCOPE');mark('admission');w.preinstall();w.verify_sandbox();publish.isolated();g_seats.preflight()
    if mode=='preflight':return {'status':'G02_SANDBOX_ONLY'}
    mark('install_runtime');release,body,pub=publish.deploy();w.need(w.publish_snapshot(release,body)==HUMAN and pub['apply_count']==1,'INSTALL')
    r=dict(status='G02_NATIVE_GROUP',base_release=release,base_target=body['target'],cli=pub['cli_version'],runtime_archive=body['runtime_sha256'],employee_archive=body['employee_sha256'],model='scripted-loopback',formal_release=False,devices={},configs={},seats={});mark('native_im')
    with g_im.company() as im,ExitStack() as stack:
        dev={e:w.enrolled(im,{'host':'g02-'+e,'tenant':'A','employee':e}) for e in IDS};p={};logs={};r.update(room=im.group,dm=im.dm)
        for e in IDS:
            computer,token=dev[e];released=None
            if e==IDS[1]:
                from released_finance import install
                mark('finance_profile');cfg,released,r['finance_profile']=install(stack,im.group,computer)
            else:
                cfg=dict(org='A',employee=e,group=im.group,dm=im.dm,human=HUMAN,employees=[dict(id=IDS[0],aliases=['销售','运营']),dict(id=IDS[1],aliases=['财务','运营'])],instance='g02-'+e)
            r['configs'][e]=cfg;r['devices'][e]=computer;port,logs[e]=stack.enter_context(provider.peer(e,split=True));mark('sales_seat' if e==IDS[0] else 'finance_seat');p[e],ready=stack.enter_context(g_seats.running(e,cfg,im.port,computer,token,port,fixture_profile=projection,released=released));r['seats'][e]=g_seats.inventory(cfg)
        w.need(not im.sql(im.group) and not im.sql(im.dm),'ROOM_NOT_FRESH')
        for name,text,actions in CASES:
            mark(name);before=im.sql(im.group);indices={e:len(logs[e]) for e in IDS};root=im.post(HUMAN,im.group,text);events={};deadline=time.monotonic()+75
            for e in IDS:events[e]=[next_event(p[e],e,im.group,deadline)]
            rows=im.sql(im.group);views=[im.view(actor,im.group) for actor in (HUMAN,PEER)];w.need(views==[rows,rows] and rows[:len(before)]==before,'MEMBER_SQL');delta=rows[len(before):]
            def emit():print('@observation '+json.dumps(dict(case=name,origin=root,events=events,sql=delta,providers={e:logs[e][indices[e]:] for e in IDS})),flush=True)
            if tuple(events[e][0]['action'] for e in IDS)!=actions or not all(events[e][0]['origin']==root for e in IDS):emit();raise ValueError('ROUTING')
            w.need(len(delta)==1+sum(a!='yield' for a in actions),'EXTRA_MESSAGE');echoes=[x['id'] for x in delta[1:]]
            for e in IDS:
                for mid in echoes:
                    ev=next_event(p[e],e,im.group,deadline);events[e].append(ev);w.need(ev['origin']==mid and ev['action']=='ignored-agent','ECHO')
            emit();w.need(all(p[e].poll() is None for e in IDS),'PROCESS_LOST')
        mark('readback');r.update(sql=im.sql(im.group),member_views={a:im.view(a,im.group) for a in (HUMAN,PEER)},sql_dm=im.sql(im.dm),provider_logs=logs)
    return r
if __name__=='__main__':
    try:print('@result '+json.dumps(main(*sys.argv[1:])),flush=True)
    except Exception as e:
        s=str(e);print('@error '+json.dumps(dict(stage=phase,code=s if re.fullmatch('[A-Z_0-9]{1,60}',s) else type(e).__name__,sites=[Path(x.filename).name+':'+str(x.lineno) for x in traceback.extract_tb(e.__traceback__)[-6:]])),flush=True);sys.exit(2)
