"""One private WSL test DB. Hold only the loopback provider, not the employee or IM."""
from contextlib import ExitStack
from pathlib import Path
import importlib.util,json,os,re,secrets,subprocess as sp,sys,time,traceback
H=Path(__file__).resolve().parent;sys.path[:0]=[str(H),str(H.parent/'g02'),str(H.parent/'g01'),str(H.parent/'a02-web')]
from gate import Gate
_spec=importlib.util.spec_from_file_location('g02_scenario',H.parent/'g02/scenario.py');_g02=importlib.util.module_from_spec(_spec);_spec.loader.exec_module(_g02);next_event=_g02.next_event
import g_im,g_seats,worker as w,projection,provider,publish
SA='A-sales';FIN='A-finance';USER='A-backup';REVIEWER='A-peer';ASK='销售，请统计本周销售。';BASIS='本周统计口径讨论';CORRECTION='更正：请改看上周，本周销售数不要发布。';EDITED='撤回本周口径；本条不需要答复。'
phase='scope'
def mark(s):
    global phase
    phase=s;print('@phase '+s,flush=True)
def committed(im):
    # Rows and clock belong to the same read-only SQL statement snapshot.
    return im._query("""SELECT json_build_object('revision',c.revision::text,'rows',
      (SELECT coalesce(json_agg(json_build_object('id',m.id,'seq',m.sequence,'room',m.conversation_id,
      'author',m.author_id,'body',m.body,'quote',m.quoted_message_id) ORDER BY m.sequence),'[]'::json)
      FROM messages m WHERE m.company_id=c.company_id AND m.conversation_id=c.conversation_id))
      FROM de_group_clock c WHERE c.company_id='A' AND c.conversation_id=:'room';""",room=im.group)
def visible(snapshot):return [{k:v for k,v in row.items() if k!='seq'} for row in snapshot['rows']]
def fixture_mutation(im,kind,root,nonce):
    # Only a generated human message in THIS fresh, private test store can be touched.
    assert kind in ('edit','delete') and im._active and im._directory.parent==Path('/tmp') and im._directory.name.startswith('g01-im-')
    assert Path('/proc/self/cgroup').read_text().strip()=='0::/system.slice/weyai-g03-'+nonce+'.scope' and Path('/proc/self/ns/pid').exists() and not Path('/mnt/d').exists();h=im._helper
    sql=("UPDATE messages SET body=:'replacement'" if kind=='edit' else 'DELETE FROM messages')+" WHERE current_database()='t03_test' AND company_id='A' AND conversation_id=:'room' AND id=:'root' AND author_id='A-backup' AND body=:'old' RETURNING id;"
    proc=sp.run([*h.AS_POSTGRES,f'{h.PG}/psql','-XAtqw','-h',str(im._directory/'s'),'-p','35432','-d','t03_test','-v','ON_ERROR_STOP=1','--set=room='+im._id(im.group),'--set=root='+im._id(root),'--set=old='+ASK,'--set=replacement='+EDITED],env={**h.CLEAN_ENV,'PGOPTIONS':'-c statement_timeout=3000'},input=sql.encode(),capture_output=True,timeout=4)
    w.need(proc.returncode==0 and proc.stdout.decode().splitlines()==[root],'FIXTURE_EXACT_ROW')
def main(mode,nonce):
    assert __debug__ and mode in ('accept','preflight') and re.fullmatch('[0-9a-f]{16}',nonce);print('@namespace '+os.readlink('/proc/self/ns/mnt'),flush=True);cg='/system.slice/weyai-g03-'+nonce+'.scope';w.need(Path('/proc/self/cgroup').read_text().strip()=='0::'+cg and Path('/sys/fs/cgroup'+cg,'memory.swap.max').read_text().strip()=='0','SCOPE');mark('admission');w.preinstall();w.verify_sandbox();publish.isolated();g_seats.preflight()
    if mode=='preflight':return {'status':'G03_SANDBOX_ONLY'}
    mark('install_runtime');release,body,pub=publish.deploy();w.need(w.publish_snapshot(release,body)==USER and pub['apply_count']==1,'INSTALL');gate=Gate()
    with g_im.company() as im,ExitStack() as stack:
        mark('device');creds={e:w.enrolled(im,{'host':'g03-'+e,'tenant':'A','employee':e}) for e in (SA,FIN)};computer,token=creds[SA];cfg=dict(org='A',employee=SA,group=im.group,dm=im.dm,human=USER,employees=[dict(id=SA,aliases=['销售','运营']),dict(id=FIN,aliases=['财务','运营'])],instance='g03-sales');port,logs=stack.enter_context(provider.peer(SA,split=True,on_tool_result=gate.on_result));p,ready=stack.enter_context(g_seats.running(SA,cfg,im.port,computer,token,port,fixture_profile=projection));seat=g_seats.inventory(cfg)
        def ev(root,action):
            e=next_event(p,SA,im.group,time.monotonic()+65);w.need(e['origin']==root and e['action']==action,'WRONG_OBSERVATION');return e
        w.need(not im.sql(im.group) and not im.sql(im.dm),'FRESH');basis=im.post(USER,im.group,BASIS);ev(basis,'yield');seed=committed(im)
        for kind in ('correction','edit','delete'):
            mark(kind);start=len(logs)
            with gate.armed() as slot:
                root=im.post(USER,im.group,ASK,quote=basis);w.need(slot['arrived'].wait(52),'TOOL_RESULT_NOT_SEEN');trace=slot['trace'];before=committed(im);w.need(before['rows'][-1]['id']==root and before['rows'][-1]['body']==ASK,'DRAFT_NOT_PENDING');change=root
                if kind=='correction':
                    _,m=im._api(REVIEWER,'/api/conversations/'+im.group+'/messages',method='POST',body=dict(body=CORRECTION,clientId='g03-'+secrets.token_hex(16),quotedMessageId=basis),expected=202);change=im._id(m['id'])
                else:fixture_mutation(im,kind,root,nonce)
                after=committed(im);member_views={a:im.view(a,im.group) for a in (USER,REVIEWER)};w.need(all(view==visible(after) for view in member_views.values()) and before['revision']!=after['revision'],'COMMITTED_CHANGE');trace['commit_read_ns']=time.monotonic_ns();trace['release_ns']=time.monotonic_ns();slot['release'].set();event=ev(root,'held');trace['observed_ns']=time.monotonic_ns()
            held=committed(im);out=dict(case=kind,root=root,change=change,basis=basis,before=before,after=after,after_held=held,views_before_release=member_views,event=event,provider=logs[start:],barrier=trace);print('@observation '+json.dumps(out),flush=True);w.need(held==after and event.get('invalidation',{}).get('to')==after['revision'],'OLD_DRAFT')
        mark('recovery');start=len(logs);fresh=im.post(USER,im.group,ASK,quote=basis);e=ev(fresh,'posted');echo=ev(e['reply'],'ignored-agent');final=committed(im);views={a:im.view(a,im.group) for a in (USER,REVIEWER)};w.need(all(x==visible(final) for x in views.values()) and p.poll() is None,'FINAL');print('@observation '+json.dumps(dict(case='fresh',root=fresh,event=e,echo=echo,provider=logs[start:])),flush=True)
        return dict(status='G03_INSTALLED_TOOL_INVALIDATION',release=release,base_target=body['target'],runtime_archive=body['runtime_sha256'],employee_archive=body['employee_sha256'],cli=pub['cli_version'],im_group=im.group,seed=seed,final=final,views=views,dm=im.sql(im.dm),ready=ready,seat=seat,cfg=cfg,provider=logs,model='scripted-loopback',signed_finance=False)
if __name__=='__main__':
    try:print('@result '+json.dumps(main(*sys.argv[1:])),flush=True)
    except Exception as e:
        s=str(e);print('@error '+json.dumps(dict(stage=phase,code=s if re.fullmatch('[A-Z_0-9]{1,64}',s) else type(e).__name__,sites=[Path(x.filename).name+':'+str(x.lineno) for x in traceback.extract_tb(e.__traceback__)[-6:]])),flush=True);sys.exit(2)
