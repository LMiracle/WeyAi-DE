from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import closing
import hashlib,importlib.util,json,os,re,select,shutil,sqlite3,subprocess as sp,sys,time,traceback
HERE=Path(__file__).resolve().parent;QA=HERE.parent;ROOT=HERE.parents[2];spec=importlib.util.spec_from_file_location('handoff_fixture',QA/'tenant-handoff-intent/case.py');base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base);rt=base.rt;old=base.old;need=rt.need;L=base.L
sys.path.insert(0,str(ROOT/'de-server/tenant'));from employees import Employees

def main(mode,nonce):
    need(mode=='accept' and re.fullmatch('[0-9a-f]{16}',nonce) and Path('/proc/self/cgroup').read_text().strip()=='0::/system.slice/weyai-tenant-runtime-'+nonce+'.scope','SCOPE');print('@namespace '+os.readlink('/proc/self/ns/mnt'),flush=True);rt.g_im._a02_helpers()._isolated();rt.mark('isolated_console');
    with TemporaryDirectory(dir='/tmp',prefix='handoff-panel-') as home:
        root=Path(home);keys=root/'keys';keys.mkdir();sp.run(['/usr/bin/openssl','genpkey','-algorithm','Ed25519','-out',str(keys/'lease.pem')],capture_output=True,check=True);pub=sp.check_output(['/usr/bin/openssl','pkey','-in',str(keys/'lease.pem'),'-pubout','-outform','DER'])[-32:].hex();base.setup(pub);original=rt.g_im._prepare
        def prepare(helper,folder):
            original(helper,folder);p=folder/'resident.sh';t=p.read_text();a='stage=postgres\n';need(t.count(a)==1,'PATCH');p.write_text(t.replace(a,'(cd "$M/test"; git apply --check "$project/de-im/patches/employee-handoff-preview.patch"; git apply "$project/de-im/patches/employee-handoff-preview.patch")\n'+a));p=folder/'host.fixture';t=p.read_text();a="if(req.path==='/api/de-handoffs'";need(t.count(a)==1,'METER');p.write_text(t.replace(a,"if(req.path.startsWith('/api/de-handoff-placement/')&&req.method==='GET')kind='placement_get';else "+a))
        rt.g_im._prepare=prepare;reg=root/'registry';L.init(reg);ctl=root/'ui.sqlite';actor='local-operator';org=old.TENANT;emp=old.SALE;s=Employees(ctl);s.provision(org,'隔离企业','A',actor);s.resource(org,'owner','contact','负责人');s.resource(org,'host','host-old','原主机');s.resource(org,'host','host-new','目标主机');s.save(actor,org,emp,0,dict(name='销售',owner='contact',host='host-old',groups=[],skills=[],plugins=[],soul='',agent='',memory='',rules=''))
        with rt.g_im.company() as im:
            a,_=old.pair(im,'source-'+nonce);b,_=old.pair(im,'dest-'+nonce);before=old.read_db(im);A=dict(tenant=org,employee=emp,im=emp,host='host-old',instance=a);B=A|dict(host='host-new',instance=b);lease=L.control('issue',reg,keys,700,A)['body'];wire=im._directory/'home/intent-wire';frame=dict(registry=str(reg),keys=str(keys),workspace='A',source=A,destination=B,im_port=im.port,owner_session=im.owner)
            for path in [root,keys,keys/'lease.pem',reg,reg/'anchor.sqlite',ctl]:os.chown(path,61122,65534)
            root.chmod(0o700);rfd,wfd=os.pipe();os.write(wfd,json.dumps(frame).encode());os.close(wfd);env=im._helper.CLEAN_ENV;cmd=['/usr/bin/setpriv','--reuid=61122','--regid=65534','--clear-groups','--no-new-privs','/usr/bin/python3','-IB',str(ROOT/'de-server/tenant/manage.py'),'--db',str(ctl),'serve','--port','0','--session-pipe','--handoff-fd',str(rfd)];
            def event(proc,seconds):
                need(select.select([proc.stdout],[],[],seconds)[0],'CHILD_TIMEOUT');line=proc.stdout.readline(12000);need(line and len(line)<12000,'CHILD_EOF');return json.loads(line)
            def dbrows():
                with closing(sqlite3.connect(ctl.as_uri()+'?mode=ro',uri=True)) as c:return [list(r) for r in c.execute('SELECT id,state,actor,assignment FROM console_moves ORDER BY rowid')]
            def remote():return im._query("SELECT coalesce(json_agg(json_build_array(id,source,destination,old_assignment,new_assignment,employee)),'[]'::json) FROM de_handoff_receipt WHERE workspace='A'")
            def snap():return dict(ui=dbrows(),receipt=remote(),placement=old.read_db(im),wire=wire.read_text().splitlines() if wire.exists() else [])
            with sp.Popen(cmd,pass_fds=(rfd,),env=env,stdin=sp.DEVNULL,stdout=sp.PIPE,stderr=sp.DEVNULL,bufsize=0) as srv:
                os.close(rfd)
                try:
                    entry=event(srv,12);need(set(entry)=={'origin','grant'},'SESSION');rt.mark('member_browser');
                    with TemporaryDirectory(dir=im._directory,prefix='ui-handoff-') as tmp:
                        p=Path(tmp);launcher=p/'run.sh';shutil.copyfile(QA/'a02-web/im_start.sh',launcher);shutil.copyfile(HERE/'browser.py',p/'im_ui_test.py');j=p/'jail';j.mkdir();br=sp.Popen(['unshare','--mount','--propagation','private','--pid','--fork','--kill-child','/bin/bash',str(launcher),'browser',str(j)],stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.DEVNULL,env=env,bufsize=0)
                        def report(tag):
                            ev=event(br,40);
                            if ev['stage']=='failed':rt.emit('observation',dict(browser_stop=ev['data']))
                            need(ev['stage']!='failed','UI_'+ev.get('data',{}).get('stage','').upper()+'_'+ev.get('data',{}).get('kind','').upper());need(ev['stage']==tag,'EVENT');return ev['data']
                        try:
                            assets={k:hashlib.sha256((ROOT/'de-server/tenant'/v).read_bytes()).hexdigest() for k,v in {'/handoff':'handoff.html','/handoff.js':'handoff.js','/app.js':'app.js'}.items()};br.stdin.write(json.dumps(entry|dict(src=a,dst=b,generation=before['employees'][emp]['assignment'],assets=assets)).encode()+b'\n');br.stdin.flush();cancel=report('cancelled');sc=snap();need(sc['wire']==['placement_get:200'] and sc['receipt']==[] and sc['placement']==before and [x[1] for x in sc['ui']]==['cancelled'],'CANCEL_NO_APPLY');rt.emit('observation',dict(cancel=cancel,after_cancel=sc));br.stdin.write(b'continue\n');br.stdin.flush();rt.mark('confirmed_and_reloaded');match=report('matched');sm=snap();need(sm['wire']==['placement_get:200']*3+['guarded_post:200','receipt_get:200'] and len(sm['receipt'])==1 and sm['ui'][-1][:3]==[match['id'],'confirmed',actor] and sm['placement']['employees'][emp]['device']==b and sm['receipt'][0][0]==match['id'],'CONFIRMED');rt.emit('observation',dict(matched=match,after_match=sm));need(old.request(im,im.owner,'/api/agents/A-sales/computer',dict(computerId=a,engine='claude'))[0]==200,'LATER_MOVE');br.stdin.write(b'later\n');br.stdin.close();rt.mark('superseded');last=report('verified');need(br.wait(12)==0 and last['id']==match['id'],'BROWSER_EXIT');sf=snap();need(sf['wire']==sm['wire']+['operator_move:200','receipt_get:200'] and sf['ui'][-1][1]=='superseded' and sf['receipt']==sm['receipt'] and sf['placement']['employees'][emp]['device']==a and sf['placement']['employees'][emp]['assignment'] not in (before['employees'][emp]['assignment'],sm['placement']['employees'][emp]['assignment']) and sf['placement']['employees'][old.PEER]==before['employees'][old.PEER],'NO_REPLAY');rt.emit('observation',dict(browser=last,after_superseded=sf,first=before))
                        finally:
                            if br.poll() is None:br.terminate();br.wait(8)
                finally:
                    if srv.poll() is None:srv.terminate();srv.wait(8)
    need(not root.exists(),'CLEAN');rt.mark('private_state_removed');rt.emit('result',dict(status='PASS',browser_confirms=1,im_guarded_posts=1,explicit_checks=2,refresh_im_posts=0,models=0,messages=0,formal_release=False))
if __name__=='__main__':
    try:main(*sys.argv[1:])
    except Exception as e:rt.emit('error',dict(stage=rt.phase,code=rt.safe_code(e),sites=[f'{Path(f.filename).name}:{f.lineno}' for f in traceback.extract_tb(e.__traceback__)[-4:]]));sys.exit(2)
