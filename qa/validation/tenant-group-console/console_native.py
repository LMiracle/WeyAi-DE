"""Isolated WSL PID1: real signed install -> employee-only group read -> independent SQL."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from contextlib import closing
from http.client import HTTPConnection
from threading import Thread
import json,os,re,socket,sqlite3,subprocess as sp,sys,traceback
HERE=Path(__file__).resolve().parent;QA=HERE.parent;ROOT=HERE.parents[2];sys.path.insert(0,str(QA/'tenant-runtime'));import scenario as rt
imlib=rt.g_im;w=rt.w;need=rt.need

sys.path.insert(0,str(QA/'tenant-group-membership'));from membership_case import install_test_overlay

def group_trial(mode,nonce):
    need(mode=='accept' and re.fullmatch('[0-9a-f]{16}',nonce),'ENTRY');rt.seats.preflight();print('@namespace '+os.readlink('/proc/self/ns/mnt'),flush=True);cg='/system.slice/weyai-tenant-runtime-'+nonce+'.scope';need(Path('/proc/self/cgroup').read_text().strip()=='0::'+cg and Path('/sys/fs/cgroup'+cg,'memory.swap.max').read_text().strip()=='0','SCOPE');install_test_overlay();rt.mark('isolated_cumora')
    with TemporaryDirectory(prefix='group-console-',dir='/tmp') as tmp,rt.native_company() as im:
        root=Path(tmp);emp=rt.EMPLOYEE;room=im.group;wire=im._directory/'home/probe-wire';flag=im._directory/'home/probe-window'
        def metering():flag.touch(mode=0o400);os.chown(flag,65534,65534)
        metering();im._api('A-backup','/api/auth/me');need(wire.is_file() and wire.read_text()=='other:200\n','METER_NOT_READY');flag.unlink();wire.unlink()
        _,v=im._api('A-backup','/api/conversations',method='POST',body={'title':'unjoined','members':['A-peer']},expected=201);other=im._id(v['id']);im._verify_room(other,'group',('A-backup','A-peer'));computer,token=w.enrolled(im,dict(tenant=rt.WORKSPACE,employee=emp,host=rt.HOST));rt.mark('signed_install');slot,reg=rt.install_profile(root,SimpleNamespace(fields=rt.Profile(nonce).fields|dict(groups=[room,other])))
        from employees import Employees
        from tenant_delivery import Delivery
        from runtime_gate import RuntimeGate
        from group_control import LocalChannel
        from web import make_server
        actor='qa-tenant-admin';org=rt.TENANT;store=Employees(root/'control.sqlite');delivery=Delivery(store);RuntimeGate(delivery).register(actor,org,emp,reg['digest'],computer,im.dm,f'http://127.0.0.1:{im.port}')
        def snapshot():return im._query("""SELECT json_build_object('assignment',p.runtime_assignment_id,'device',p.computer_id,'groups',(SELECT json_agg(m.conversation_id ORDER BY m.conversation_id) FROM conversation_members m JOIN conversations g ON g.company_id=m.company_id AND g.id=m.conversation_id WHERE m.company_id=p.company_id AND m.participant_id=p.id AND g.kind='group'),'messages',(SELECT count(*) FROM messages WHERE company_id='A')) FROM participants p WHERE p.company_id='A' AND p.id='A-sales' AND p.kind='agent' AND p.departed_at IS NULL;""")
        before=snapshot();need(before['device']==computer and before['groups']==[room],'SQL_SCOPE');binding=reg|dict(computer=computer,assignment=before['assignment']);boot=reg|dict(computer=computer,device_token=token,im_base=f'http://127.0.0.1:{im.port}');src=rt.SVC_SOURCES|{n:ROOT/'de-client/group'/n for n in ('membership_channel.py','tenant_membership.py')};cmd=[*w.kernel_root(),'--ro-bind',str(slot),'/profile-slot','--perms','0755','--dir','/svc',*[x for n,path in src.items() for x in ('--ro-bind',str(path),'/svc/'+n)],'--',*w.DROP,'/usr/bin/python3','-IB','/svc/membership_channel.py'];parent,child=socket.socketpair();metering();rt.mark('console_check');states=[];route=f'/api/tenants/{org}/employees/{emp}'
        with parent,child,sp.Popen(cmd,stdin=sp.PIPE,stdout=child,stderr=sp.DEVNULL,env=w.ENV) as proc:
            child.close();proc.stdin.write(rt.encode(boot));proc.stdin.close();obs=LocalChannel(parent,binding);srv,grant=make_server(store,actor,0,delivery=delivery,group_channel=obs);th=Thread(target=srv.serve_forever,daemon=True);th.start();cookie='';origin=f'http://127.0.0.1:{srv.server_port}'
            def request(url,data=None):
                nonlocal cookie
                with closing(HTTPConnection('127.0.0.1',srv.server_port,timeout=25)) as c:
                    c.request('POST' if data is not None else 'GET',url,None if data is None else rt.encode(data),{'Cookie':cookie,'Origin':origin,'Content-Type':'application/json'});r=c.getresponse();v=json.loads(r.read());need(r.status==200,'HTTP_STATUS');cookie=(r.getheader('Set-Cookie') or cookie).split(';')[0];return v
            try:
                request('/api/session',dict(grant=grant));need(request(route)['can_check_membership'] is True,'NO_ACTION');need(not wire.exists(),'IM_ON_OPEN');db_before=store.path.read_bytes()
                for group,state in [(room,'confirmed'),(other,'unconfirmed')]:
                    ask=dict(group=group,revision=1,digest=reg['digest']);reply=request(route+'/group-check',ask);need(reply==ask|dict(membership=state),'CONSOLE_RESULT');states.append(reply['membership'])
                detail=request(route);need(all(g['work_state']=='unverified' for g in detail['group_status']['groups']) and store.path.read_bytes()==db_before,'CONTROL_CHANGED');trace=wire.read_text().splitlines();need(trace==['assignment:200','runtime_identity:200','one_group:200','assignment:200','runtime_identity:200','one_group:404'],'WIRE');need(before==snapshot(),'SQL_CHANGED')
            finally:
                srv.shutdown();srv.server_close();th.join(3);parent.close()
                try:exit_code=proc.wait(timeout=5)
                except sp.TimeoutExpired:proc.kill();proc.wait();raise ValueError('READER_DID_NOT_EXIT')
            need(exit_code==0,'READER_EXIT');rt.emit('observation',dict(console=dict(states=states,group_work_verified=False,digest=reg['digest'],revision=1,tenant=org,workspace=rt.WORKSPACE,device_sql_matched=True,assignment_sql_matched=True,unchanged_store=True,wire=trace,probe_exit=exit_code)))
    need(not Path(tmp).exists(),'CLEANUP');rt.mark('private_state_removed');rt.emit('result',dict(status='PASS',group_posts=0,model_calls=0,formal_release=False))
if __name__=='__main__':
    try:group_trial(*sys.argv[1:])
    except Exception as exc:
        rt.emit('error',dict(stage=rt.phase,code=rt.safe_code(exc),sites=[f'{Path(f.filename).name}:{f.lineno}' for f in traceback.extract_tb(exc.__traceback__)[-5:]]));sys.exit(2)