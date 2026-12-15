"""One offline release, two new systemd managers, a persistent IM and two real browser turns."""
from contextlib import ExitStack, closing, contextmanager
from http.client import HTTPConnection
from importlib.util import spec_from_file_location, module_from_spec
from pathlib import Path
import hashlib, json, os, re, secrets, socket, sqlite3, stat, subprocess as sp, sys, threading, traceback

HERE=Path(__file__).resolve().parent; Q=HERE.parent; ROOT=Q.parents[1]
sys.path.insert(0,str(Q/'a02-web'))
import im_web, publish, worker

def load(name,path):
    spec=spec_from_file_location(name,path); mod=module_from_spec(spec);spec.loader.exec_module(mod);return mod

cold=load('cold_seat',Q/'seat-coldboot/scenario.py'); q=cold.q; v=cold.v
MODEL_PORT=18444
phase='entry'; evidence={'boots':[]}

def mark(name):
    global phase
    phase=name;print('@phase '+name,flush=True)

def need(ok,tag):
    if not ok:raise RuntimeError(tag)


def provision(scope):
    mark('provision_guest_os');os.umask(0o022);cold.private_root(scope)
    for i,(rel,pin) in enumerate(v.PINS.items()):
        need(q.filehash(ROOT/rel)==pin,'BASE_PACKAGE_HASH');dst='/qa/frozen-'+str(i)+'.deb';q.bind(ROOT/rel,q.target(dst));q.inside('dpkg','-i',dst)
    for pkg in ('weyai-de-worker-host','weyai-de-im-link'):
        need(q.inside('dpkg-query','-W','-f=${Status}',pkg)=='install ok installed' and not q.inside('dpkg','--verify',pkg),'DPKG_STATUS')
    # The receiver writes directly to the guest's installation tree. Do not copy an earlier installation.
    q.bind(publish.SEAT,q.target('/var/lib/weyai-de/seat'))
    need(os.path.samefile(publish.SEAT,q.target('/var/lib/weyai-de/seat')),'TARGET_VOLUME')
    for unit in (cold.W,cold.S):need(q.inside('systemctl','--root=/','is-enabled',unit,rc=1)=='disabled','NOT_FRESH')
    mark('browser_approve_and_ssh_install');os.umask(0o077);digest,body,p=publish.deploy();os.umask(0o022)
    need(digest==p['approval_digest']==p['installed_digest'] and p['apply_count']==1 and p['denied']=={'wrong_binding':'BINDING','tampered_signature':'SIGNATURE'},'INSTALL_RECEIPT')
    need(q.filehash(q.target(q.SEAT+'/release.json'))==digest,'TARGET_INSTALL');evidence['publish']=p
    for name in ('employee','runtime'):
        pubkey=publish.TRUST/(name+'.der');need(q.filehash(pubkey)==body[name+'_root'],'TRUST_ROOT');q.write('/opt/weyai-de/trusted/'+pubkey.name,pubkey.read_bytes())
    q.write('/etc/weyai-de/approval.json',cold.canon(dict(release=digest,binding=body['binding'],target=body['target'])),0o600)
    need(json.loads(q.inside('python3','-IB',q.PUB,'prepare'))==dict(release=digest,status='PUBLISHED'),'PUBLISHED_IMAGE')
    account=json.loads(q.inside('python3','-IB',q.PUB,'check-account'))
    mark('deploy_boot_components');from seat_boot_delivery import BootDelivery,boot_api,ENABLE,PAYLOAD
    from ledger import Principal
    machine=q.target('/etc/machine-id').read_text().strip();bundle=ROOT/'de-client/dist/pilot1/weyai-de-seat-boot_0.1.0-pilot1.zip';db=Path('/tmp/cold-web-release.db')
    need(not any(os.path.lexists(q.target(f)) for f in [*ENABLE,*[row[0] for row in PAYLOAD.values()]]),'PREEXISTING_BOOT_OUTPUT')
    ctl=BootDelivery(db,q.ROOT,bundle,body['target'],body['binding'],machine,digest)
    users={name:secrets.token_urlsafe(32) for name in ('viewer','publisher','deployer')};identities={t:Principal('A','fixture-'+name,name) for name,t in users.items()}
    with boot_api(ctl,identities.get) as srv:
        t=threading.Thread(target=srv.serve_forever,daemon=True);t.start()
        try:
            def request(role, suffix='',value=None):
                h={'Authorization':'Bearer '+users[role],'Content-Type':'application/json'}
                with closing(HTTPConnection('127.0.0.1',srv.server_address[1],timeout=16)) as conn:
                    conn.request('GET' if value is None else 'POST','/v1/employees/A-sales/release'+suffix,None if value is None else json.dumps({'digest':value}),h);r=conn.getresponse();need(r.status==200,'BOOT_API_'+str(r.status));return json.loads(r.read(65537))
            review=request('viewer');key=review['digest'];need(review['release']['base_release']==digest,'BOOT_BASE');request('publisher','/approve',key);request('deployer','/deploy',key);facts=request('viewer')['last_receipt']
        finally:srv.shutdown();t.join(5)
    need(facts['machine_id']==machine and facts['base_release']==digest and facts['release']==key and all(q.filehash(q.target(dst))==sha for dst,sha,_ in PAYLOAD.values()) and all(os.readlink(q.target(k))==val for k,val in ENABLE.items()),'BOOT_READBACK')
    with sqlite3.connect(db.as_uri()+'?mode=ro',uri=True) as conn:need(conn.execute("select count(*) from journal where event='dispatch_reserved'").fetchone()==(1,),'BOOT_DISPATCH')
    evidence['boot_delivery']=facts;evidence['deb_sha256']=v.PINS
    return digest,body,account


def placement(im):
    sql="""select json_build_object('computer',c.id,'assignment',p.runtime_assignment_id,'employee',p.id,'last_seen',extract(epoch from c.last_seen_at),'device_count',(select count(*) from computers where company_id='A')) from participants p join computers c on c.id=p.computer_id and c.company_id=p.company_id where p.company_id='A' and p.id='A-sales' and c.revoked_at is null"""
    val=sp.check_output([*im_web.AS_POSTGRES,im_web.PG+'/psql','-XAtqw','-h',str(im._directory/'s'),'-p','35432','-d','t03_test','-c',sql],env={**im_web.CLEAN_ENV,'PGOPTIONS':'-c default_transaction_read_only=on'},stderr=sp.DEVNULL,timeout=7)
    return json.loads(val)


def counts(relay):
    with relay.lock:
        return {n:sum(r['path']==p and r['origin_status']==200 for r in relay.origin) for n,p in [('sse','/runtime/wake-stream'),('heartbeat','/api/computers/heartbeat')]}


@contextmanager
def model_at(namespace,question,answer):
    # Only create a loopback socket in the employee's new netns. The QA model stays outside the guest.
    code="import os,socket,sys; assert os.geteuid()!=0 and socket.if_nameindex()==[(1,'lo')]; ch=socket.socket(fileno=int(sys.argv[1])); s=socket.socket(); s.bind(('127.0.0.1',18444)); s.listen(4); socket.send_fds(ch,[b'M'],[s.fileno()]); s.close();ch.close()"
    with ExitStack() as stack:
        a,b=socket.socketpair();stack.enter_context(a);stack.enter_context(b);a.settimeout(4)
        sp.run(['nsenter','--net='+str(namespace),'--','setpriv','--reuid=65534','--regid=65534','--clear-groups','--no-new-privs','--','python3','-IB','-c',code,str(b.fileno())],env=im_web.CLEAN_ENV,pass_fds=(b.fileno(),),stdin=sp.DEVNULL,stdout=sp.DEVNULL,stderr=sp.DEVNULL,timeout=8,check=True)
        msg,fds,*_=socket.recv_fds(a,8,1);need(msg==b'M' and len(fds)==1,'MODEL_LISTENER');listener=stack.enter_context(socket.socket(fileno=fds[0]));need(listener.getsockname()==('127.0.0.1',MODEL_PORT),'MODEL_BIND');yield stack.enter_context(cold.tls.ScriptedModel(listener,question,answer))


def run(scope):
    need(__debug__ and os.getpid()==1 and os.geteuid()==0 and re.fullmatch('weyai-qa-[a-f0-9]{16}',scope) and Path('/proc/self/cgroup').read_text().strip()=='0::/system.slice/'+scope+'.scope','SCOPE')
    print('@namespace '+os.readlink('/proc/self/ns/mnt'),flush=True);need(Path('/sys/fs/cgroup/system.slice',scope+'.scope','memory.swap.max').read_text().strip()=='0','NO_SWAP');publish.isolated()
    digest,body,account=provision(scope);target=body['target'];os.umask(0o077)
    mark('pair_in_new_tenant');ca,leaves=cold.tls.certificates(Path('/tmp/cold-web-pki'));q.write(cold.CA,Path(ca).read_bytes(),0o600)
    q.write(cold.REG,cold.canon(dict(release=digest,parent='deuplink0',parent_mac=v.MAC,source=v.SRC,endpoint=v.END)),0o600)
    with im_web.company() as im, ExitStack() as stack:
        dev,token=worker.enrolled(im,target);initial=placement(im);need(initial['computer']==dev and initial['device_count']==1 and im.rows()==[],'ASSIGNMENT');evidence['enrollment']=initial
        boot=q.write(q.BOOT,cold.canon(dict(release=digest,computer=dev,device_token=token,im_base='http://127.0.0.1:18443',model_base=f'http://127.0.0.1:{MODEL_PORT}/v1'))+b'\n',0o600);bootmark=cold.idmark(boot)
        relay=None; prior=[];epochs=[];scopes=[]; receipts=evidence['boots'];pg=im._directory/'pg/postmaster.pid';pgmark=pg.read_bytes().splitlines()[0]
        for i in (1,2):
            mark('natural_boot_'+str(i));before=placement(im)
            with cold.manager(scope,'cold-'+str(i)) as (pid,launcher,gate,packets):
                if relay is None:
                    relay=stack.enter_context(cold.tls.TlsIngress(leaves['pinned'][0],im.port));binding=q.write(cold.BINDING,cold.canon(dict(release=digest,org='A',employee='A-sales',im=target['im'],computer=dev,device_sha256=hashlib.sha256(token.encode()).hexdigest(),host=cold.tls.HOST,ip=cold.tls.IP,port=relay.server_address[1],cert_sha256=leaves['pinned'][1])),0o600);bindmark=cold.idmark(binding);del token
                with relay.lock:relay.wake_token=None
                base=counts(relay);root,states=cold.natural_boot(pid,launcher,gate);ready=cold.m.until(lambda:cold.unix_presence(root),32,'EMPLOYEE_NOT_READY');cold.m.until(lambda:counts(relay)['heartbeat']>base['heartbeat'],38,'NO_HEARTBEAT');device=placement(im);audit=cold.m.audit_worker(pid,ready,account,dev,digest);props=audit['properties']
                need(counts(relay)['sse']>base['sse'] and device['last_seen']>before['last_seen'] and device['assignment']==initial['assignment'] and device['computer']==dev and device['device_count']==1 and props['NRestarts']=='0' and gate['fresh']['preboot_pins_absent'],'BOOT_IDENTITY')
                rec=dict(generation=ready['worker'],invocation=props['InvocationID'],pid1_epoch=gate['pid_epoch'],run_marker=gate['marker'],namespaces=gate['fresh']['ns'],fresh_run=gate['fresh']['preboot_pins_absent'],release=ready['release'],device=device,before_seen=before['last_seen'],before=base,after=counts(relay),worker_ppid=audit['ppid']);receipts.append(rec)
                if i==2:need(all(rec[k]!=receipts[0][k] for k in ('generation','invocation','pid1_epoch','run_marker')) and rec['namespaces']['pid']!=receipts[0]['namespaces']['pid'],'NOT_COLD_BOOT')
                mark('browser_private_reply_'+str(i));need(im.rows()==prior and pg.read_bytes().splitlines()[0]==pgmark,'DM_REPLACED');a=100*i+secrets.randbelow(90);b=secrets.randbelow(890)+100;question=f'请汇总两笔合成金额：{a}元和{b}元，只返回合计。';answer=f'合计{a+b}元。'
                with model_at(root/cold.PIN_EMP.lstrip('/'),question,answer) as model:
                    try:view=im.ask(question,answer)
                    finally:rec.update(sql=im.rows(),model=model.counts(),service_state=cold.m.props(pid))
                need(view['authMeId']==evidence['publish']['config_owner']=='A-backup' and view['room']==im.room and view['quoteJump'] and view['chromiumSandbox'] and rec['model']=={'requests':1,'matched':1},'WEB_RECEIPT');rec['web']=view
                prior+= [dict(id=view['origin'],room=im.room,author='A-backup',body=question,quote=None),dict(id=view['reply'],room=im.room,author='A-sales',body=answer,quote=view['origin'])];need(prior==rec['sql'],'SQL_MESSAGES')
                def committed():
                    with sqlite3.connect(q.target(q.STATE).as_uri()+'?mode=ro',uri=True) as db:
                        return (db.execute('select id from anchor where room=?',(im.room,)).fetchone()==(view['reply'],) and {row for row in db.execute('select room,id from origin')}=={(r['room'],r['id']) for r in prior if r['quote'] is None} and [json.loads(r[0]) for r in db.execute('select value from scope')]==[[target,dev,initial['assignment']]])
                cold.m.until(committed,7,'CLAIM_READBACK');rec['claim_rows']=i;scopes.append(q.target(q.STATE).stat().st_ino)
            need(cold.idmark(boot)==bootmark and cold.idmark(binding)==bindmark and not any(q.target('/run').iterdir()),'SEAT_NOT_RESET');rec['manager_gone']=not Path('/proc',str(pid)).exists();need(rec['manager_gone'],'OLD_MANAGER_ALIVE')
        need(scopes[0]==scopes[1] and len(prior)==4 and q.filehash(q.target(q.STORE+'/release.json'))==digest,'FINAL_RELEASE');evidence.update(room=im.room,provider='scripted-loopback',apply_count=1,device_pairs=1,external_model_requests=0,final_rows=im.rows(),source_release=digest,guest_state_preserved=True)
    return dict(status='PASS_WSL_COLDBOOT_WEB_DM',**evidence)

if __name__=='__main__':
    try:r=run(sys.argv[1]);print('@result '+json.dumps(r,ensure_ascii=True),flush=True)
    except Exception as e:
        tag=str(e) if type(e) in (ValueError,RuntimeError) and re.fullmatch('[A-Za-z0-9_:-]{1,100}',str(e)) else type(e).__name__
        print('@error '+json.dumps(dict(stage=phase,code=tag,sites=[Path(f.filename).name+':'+str(f.lineno) for f in traceback.extract_tb(e.__traceback__)[-6:]],observed=evidence),ensure_ascii=True),flush=True);sys.exit(2)
