"""Isolated WSL PID1: real signed install -> employee-only group read -> independent SQL."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import json,os,re,subprocess as sp,sys,traceback
HERE=Path(__file__).resolve().parent;QA=HERE.parent;ROOT=HERE.parents[2];sys.path.insert(0,str(QA/'tenant-runtime'));import scenario as rt
imlib=rt.g_im;w=rt.w;need=rt.need

def install_test_overlay():
    prepare=imlib._prepare
    def scoped(helper,folder):
        prepare(helper,folder);launcher=folder/'resident.sh';s=launcher.read_text();anchor='stage=postgres\n';need(s.count(anchor)==1,'PATCH_ANCHOR');launcher.write_text(s.replace(anchor,'(cd "$M/test"; git apply --check "$project/de-im/patches/employee-group-membership-read.patch"; git apply "$project/de-im/patches/employee-group-membership-read.patch")\n'+anchor))
        host=folder/'host.fixture';s=host.read_text();anchor="app.use('/api',api); app.use('/runtime',runtimeRouter)";need(s.count(anchor)==1,'ROUTE_ANCHOR');host.write_text(s.replace(anchor,"""app.use((req,res,next)=>{
          let metered=false; try { readFileSync('../home/probe-window'); metered=true } catch {}
          if(metered){const name=req.method==='GET' && req.path==='/api/computers/me/agents'?'assignment':
            req.method==='POST' && req.path==='/api/agents/A-sales/runtime-token'?'runtime_identity':
            req.method==='GET' && req.path.startsWith('/runtime/de-group-membership/')?'one_group':'other';
            res.once('finish',()=>appendFileSync('../home/probe-wire',`${name}:${res.statusCode}\\n`,{mode:0o600}));}
          next();}); """+anchor))
    imlib._prepare=scoped

def group_trial(mode,nonce):
    need(mode=='accept' and re.fullmatch('[0-9a-f]{16}',nonce),'ENTRY');rt.seats.preflight();print('@namespace '+os.readlink('/proc/self/ns/mnt'),flush=True);cg='/system.slice/weyai-tenant-runtime-'+nonce+'.scope';need(Path('/proc/self/cgroup').read_text().strip()=='0::'+cg and Path('/sys/fs/cgroup'+cg,'memory.swap.max').read_text().strip()=='0','SCOPE');install_test_overlay();rt.mark('isolated_cumora');
    with TemporaryDirectory(prefix='tenant-member-',dir='/tmp') as tmp,rt.native_company() as im:
        root=Path(tmp);emp=rt.EMPLOYEE;room=im.group
        wire=im._directory/'home/probe-wire';window=im._directory/'home/probe-window'
        # Service runs as nobody; PID1's private umask masks touch(mode=0644).
        # Give only the service UID read access to the empty observation flag, never to a token.
        window.touch(mode=0o400);os.chown(window,65534,65534)
        im._api('A-backup','/api/auth/me');need(wire.is_file() and wire.read_text()=='other:200\n','METER_NOT_READY');window.unlink();wire.unlink()
        _,r=im._api('A-backup','/api/conversations',method='POST',body={'title':'separate','members':['A-peer']},expected=201);other=im._id(r['id']);need(room!=other,'SEPARATE_GROUP');im._verify_room(other,'group',('A-backup','A-peer'));computer,token=w.enrolled(im,dict(tenant=rt.WORKSPACE,employee=emp,host=rt.HOST))
        rt.mark('signed_group_config');p=rt.Profile(nonce).fields|dict(groups=[room,other]);slot,reg=rt.install_profile(root,SimpleNamespace(fields=p));wire=im._directory/'home/probe-wire';window=im._directory/'home/probe-window';src=dict(rt.SVC_SOURCES,tenant_membership=ROOT/'de-client/group/tenant_membership.py');src['tenant_membership.py']=src.pop('tenant_membership');cmd=[*w.kernel_root(),'--ro-bind',str(slot),'/profile-slot','--perms','0755','--dir','/svc',*[v for n,f in src.items() for v in ('--ro-bind',str(f),'/svc/'+n)],'--',*w.DROP,'/usr/bin/python3','-IB','/svc/tenant_membership.py'];boot=dict(**reg,computer=computer,device_token=token,im_base=f'http://127.0.0.1:{im.port}')
        def probe(group,ok):
            z=sp.run(cmd,input=rt.encode(boot|dict(group=group)),env=w.ENV,capture_output=True,timeout=28);need(len(z.stdout)<2048 and not z.stderr,'PRIVATE_PROBE_OUTPUT');v=json.loads(z.stdout);need(z.returncode==(0 if ok else 2),'PROBE_EXIT');return v
        def sql():
            return im._query("""SELECT json_build_object('employee',p.id,'device',p.computer_id,'assignment',p.runtime_assignment_id,'workspace',p.company_id,'rooms',(SELECT json_agg(m.conversation_id ORDER BY m.conversation_id) FROM conversation_members m JOIN conversations g ON g.id=m.conversation_id AND g.company_id=m.company_id WHERE m.participant_id=p.id AND m.company_id=p.company_id AND g.kind='group'), 'messages',(SELECT count(*) FROM messages WHERE company_id='A')) FROM participants p WHERE p.id='A-sales' AND p.company_id='A' AND p.kind='agent' AND p.departed_at IS NULL;""")
        before=sql();need(before['rooms']==[room] and before['device']==computer,'SQL_BASELINE');window.touch(mode=0o400);os.chown(window,65534,65534);rt.mark('one_group_read');good=probe(room,True);need(good==dict(format='de-member-observation/1',target=reg['target'],digest=reg['digest'],revision=1,assignment=before['assignment'],computer=computer,group=room,membership='confirmed'),'RECEIPT');rt.mark('configured_nonmember');denied=probe(other,False);need(denied=={'error':'MEMBERSHIP_UNCONFIRMED'},'DENIAL');rt.mark('outside_install');need(probe(im.dm,False)==denied,'OUTSIDE_INSTALL');trace=wire.read_text().splitlines();window.unlink();expected=['assignment:200','runtime_identity:200','one_group:200','assignment:200','runtime_identity:200','one_group:404'];need(trace==expected,'WIRE');need(sql()==before,'SQL_CHANGED');rt.emit('observation',dict(membership=good,wire=trace,configured_nonmember='unconfirmed',outside_install_requests=0,history_delta=0,group_work_verified=False,signed_install_digest=reg['digest']));
    need(not Path(tmp).exists(),'CLEANUP');rt.mark('private_state_removed');rt.emit('result',dict(status='PASS',group_probes=2,matching_group_reads=1,group_posts=0,model_calls=0,formal_release=False))

if __name__=='__main__':
    try:group_trial(*sys.argv[1:])
    except Exception as exc:
        rt.emit('error',dict(stage=rt.phase,code=rt.safe_code(exc),sites=[f'{Path(f.filename).name}:{f.lineno}' for f in traceback.extract_tb(exc.__traceback__)[-5:]]));sys.exit(2)
