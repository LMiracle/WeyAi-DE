"""v0.2 dual-role Windows workspace launcher. No remote model or shared server."""
from contextlib import ExitStack
import importlib.util,json,os,re,secrets,subprocess as sp,sys,tempfile,threading,time,webbrowser
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[1];QA=ROOT/'qa/validation'
sys.path[:0]=[str(HERE),str(ROOT/'de-server/sales'),str(ROOT/'de-server/tenant')]
import team_bundle as payload, sales_model as model
from sales_member import entry
from control import Targets,Trial
from web import make_server
from store import need
spec=importlib.util.spec_from_file_location('private_transport',QA/'tenant-single-console/run.py')
t=importlib.util.module_from_spec(spec);spec.loader.exec_module(t)
VERSION='0.2-team';ACTOR='team-operator'


def script_for(bases,nonce,smoke):
    a,b=bases['A-sales'],bases['A-finance']
    need(a!=b and all(re.fullmatch(r'/tmp/weyde-profile-[A-Za-z0-9]{10}',v) for v in (a,b)),409,'PRIVATE_DIRECTORY')
    s=t.shell(a,nonce,True).decode()
    s=t.exact_replace(s,'exec 9< '+a,'exec 7< '+b+'\nexec 9< '+a)
    s=t.exact_replace(s,'exec 9<&-',"""exec 9<&-
install -d -m700 /tmp/finance-profile-import
mount --bind /proc/1/fd/7 /tmp/finance-profile-import
exec 7<&-""")
    s=t.exact_replace(s,'qa/validation/tenant-single-console/private_seat.py','de-server/team/seat.py')
    if smoke:s=t.exact_replace(s,'member-web <&8','browser-smoke <&8')
    return s.encode()


def provision(org,db,group):
    store=t.Employees(db)
    store.provision(org,'v0.2 销售与财务协作','A',ACTOR)
    store.resource(org,'owner',payload.OWNER,'试用负责人')
    store.resource(org,'group',group,payload.TITLE)
    for emp,host in payload.HOSTS.items():
        store.resource(org,'host',host,'本机 WSL · '+host)
        store.save(ACTOR,org,emp,0,payload.draft(emp,group))
    return store


def run(smoke=False):
    nonce=secrets.token_hex(8);org='windows-chat-'+nonce;rec=dict(version=VERSION,mode='browser-smoke' if smoke else 'interactive',private={},private_phases=[],windows={},cleanup={},exit=2);dest=QA/'team-v02/evidence'/nonce;dest.mkdir(parents=True);print('team evidence:',dest.relative_to(ROOT).as_posix(),flush=True);bases={};peer=None;unit='weyai-tenant-runtime-'+nonce+'.scope';wsl=[str(Path(os.environ['SystemRoot'])/'System32/wsl.exe'),'-d','Ubuntu-22.04'];user=wsl+['-u',t.USER,'--cd','/','--exec'];root=wsl+['-u','root','--cd',str(ROOT),'--exec',*t.WSL_ENV];stage='package_and_local_model'
    try:
        for emp in payload.HOSTS:payload.read(emp)
        models=ExitStack();local=models.enter_context(model.local());stage='isolated_seat'
        need(sp.check_output(user+['/usr/bin/id','-u'],timeout=15).strip()==b'65534',409,'WSL_ACCOUNT')
        for emp in payload.HOSTS:
            bases[emp]=sp.check_output(user+['/usr/bin/mktemp','-d','/tmp/weyde-profile-XXXXXXXXXX'],timeout=12).decode().strip()
        peer=t.Private(root,unit,script_for(bases,nonce,smoke),rec,lifetime=495 if smoke else 1800)
        setup=peer.receive(110)
        need(set(setup)=={'devices','group'} and set(setup['devices'])==set(payload.PINS),409,'SETUP')
        rec['roster']=dict(setup,tenant=org)
        stage='workbench'
        with tempfile.TemporaryDirectory(dir=dest,prefix='private-') as tmp,ExitStack() as stack:
            tmp=Path(tmp);store=provision(org,tmp/'control.sqlite',setup['group'])
            seat=Targets(t.USER,bases,peer,org,setup['group']);delivery=t.Delivery(store,seat)
            web=stack.enter_context(entry(peer,rec.setdefault('member_entry',{}),payload.OWNER))
            other=stack.enter_context(entry(peer,rec.setdefault('peer_entry',{}),'A-peer'))
            trial=Trial(delivery,setup,ACTOR,web,other)
            srv,grant=make_server(store,ACTOR,0,delivery=delivery,local_trial=trial);origin='http://127.0.0.1:'+str(srv.server_port);url=origin+'/#'+grant;th=threading.Thread(target=srv.serve_forever,daemon=True);th.start();stack.callback(srv.server_close);stack.callback(th.join,5);stack.callback(srv.shutdown);stop=threading.Event();stats=rec['local_model']=dict(name=model.MODEL,digest=model.PIN,accepted=0,remote_calls=0);stage='interaction'
            def pump():
                while not stop.wait(.12):
                    if not trial.pins:continue
                    try:
                        q=peer.request({'op':'model_take'},timeout=5).get('work')
                        if q is None:continue
                        try:ans=local.infer(q['messages']);stats['accepted']+=1
                        except Exception as e:ans=None;stats['error']=t.safe(e)
                        peer.request(dict(op='model_finish',employee=q['employee'],id=q['id'],answer=ans),timeout=6)
                    except Exception as e:stats['channel_error']=t.safe(e);return
            poll=threading.Thread(target=pump,daemon=True);poll.start()
            try:
                if smoke:
                    sys.path.insert(0,str(QA/'team-v02'));from team_browser import exercise
                    rec['browser']=exercise(origin,grant,web.origin,trial.other.origin,setup['group'],nonce,tmp,rec)
                else:
                    print('v0.2 销售与财务协作 | 本机 Ollama | 已准备。保持窗口开启；按 Enter 停止并清理本场。',flush=True);webbrowser.open(url);input()
            finally:
                stop.set();poll.join(25)
                rec['windows']['calls']=seat.calls;rec['pins']=trial.pins;rec['windows']['control']=t.read_control(store)
        stage='cleanup';peer.close();rec['closed']=True;rec['exit']=0
    except (Exception,KeyboardInterrupt) as e:rec['error']=dict(stage=stage,code=t.safe(e));print('双岗群聊:',stage,t.safe(e),flush=True)
    finally:
        if peer and not rec.get('closed'):
            try:peer.close()
            except Exception:pass
        if peer:
            try:t._check_cleanup(root,unit,rec.get('mount_namespace'));rec['cleanup']['scope']=True
            except Exception:rec['exit']=2
        removed=[]
        for base in bases.values():
            if not re.fullmatch(r'/tmp/weyde-profile-[A-Za-z0-9]{10}',base):continue
            v=sp.run(user+['/bin/rm','-rf','--',base],capture_output=True,timeout=15)
            removed.append(v.returncode==0 and sp.run(user+['/usr/bin/test','!','-e',base],capture_output=True,timeout=10).returncode==0)
        rec['cleanup']['slot']=len(removed)==2 and all(removed)
        if 'tmp' in locals():rec['cleanup']['windows']=not tmp.exists()
        if rec['exit']==0 and not (rec.get('private_exit')==0 and all(rec['cleanup'].get(k) for k in ('slot','scope','windows'))):rec['exit']=2
        if 'models' in locals():
            try:models.close();rec['cleanup']['local_model']=True
            except Exception:rec['exit']=2;rec['cleanup']['local_model']=False
        if smoke and rec['exit']==0:
            try:
                from team_browser import reconcile
                reconcile(rec);rec['team_verified']=True
            except Exception as e:rec['exit']=2;rec['error']=dict(stage='audit',code=t.safe(e))
        (dest/'receipt.json').write_text(json.dumps(rec,ensure_ascii=False,indent=2)+'\n',encoding='utf8');print('TEAM_RESULT',rec['exit'],rec.get('error'),flush=True)
    return rec['exit']
if __name__=='__main__':sys.exit(run(sys.argv[1:]==['--smoke']))