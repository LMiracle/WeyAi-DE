"""Two enrolled discussions. Only human member actions enter Cumora; the employee's stdin closes at boot."""
from contextlib import contextmanager,closing
from pathlib import Path
import json,os,re,sqlite3,subprocess as sp,sys,traceback
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];sys.path[:0]=[str(HERE),str(HERE.parent/'a02-web'),str(ROOT/'de-server/release'),str(ROOT/'de-client/distribution')]
import decision_delivery as dd,worker as w
from ledger import Principal,Refused
phase='scope';report={};STATE=Path('/var/lib/de-decisions');NODE=Path('/root/.nvm/versions/node/v24.14.1/bin/node');SLOT=Path('/opt/weyai-de/decision-addon')
EMP='A-sales';OWN='A-backup';REQ='A-requester';PEER='A-peer';VIEW='A-viewer';BASIS='本条讨论的退款口径已确认：按退款日扣除退款。';ACK='已将确认的退款口径回复给对应的发起人。';ASK='请引用你要确认的那条问题，再说明退款是否扣除。'

def mark(s):
    global phase
    phase=s;print('@phase '+s,flush=True)

def cmd():
    current=w.STORE/'current';return [*w.kernel_root(),*[x for d in ('/var','/var/lib','/etc','/etc/weyai-de','/opt','/opt/weyai-de','/opt/weyai-de/base','/opt/weyai-de/base/active') for x in ('--perms','0755','--dir',d)],'--bind',str(STATE),str(STATE),'--ro-bind',str(NODE),'/node','--ro-bind',str(SLOT),'/adapter','--ro-bind',str(SLOT/'decisions.json'),'/etc/weyai-de/decisions.json','--ro-bind',str(current/'release.json'),'/opt/weyai-de/base/release.json','--ro-bind',str(current/'active/manifest.json'),'/opt/weyai-de/base/active/manifest.json','--chdir',str(STATE),'--setenv','HOME',str(STATE),'--',*w.DROP]

@contextmanager
def running(port,dev,tok):
    with sp.Popen([*cmd(),'/node','/adapter/owner-device.mjs'],stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.DEVNULL,env=w.ENV,umask=0o022,bufsize=0) as p:
        try:
            p.stdin.write(json.dumps(dict(im=f'http://127.0.0.1:{port}',computer=dev,token=tok)).encode());p.stdin.close();yield p
        finally:
            if p.poll() is None:
                p.terminate()
                try:p.wait(5)
                except sp.TimeoutExpired:p.kill();p.wait(4)

def action(p,mid,room,out,n):
    evt=w.event(p,'decision',35);w.need(evt==dict(event='decision',dm=room,origin=mid,outcome=out,pending=n),'DECISION_MISMATCH');return evt

def discussions():
    with closing(sqlite3.connect((STATE/'state.sqlite').as_uri()+'?mode=ro',uri=True)) as db:
        db.row_factory=sqlite3.Row;return [dict(r) for r in db.execute('select dm,origin,question,requester,status,decision,reply from discussion order by rowid')]

def main(mode,nonce,pin):
    assert __debug__ and mode in ('preflight','accept') and re.fullmatch('[a-f0-9]{16}',nonce);print('@namespace '+os.readlink('/proc/self/ns/mnt'),flush=True);cg='/system.slice/weyai-a04-'+nonce+'.scope';w.need(Path('/proc/self/cgroup').read_text().strip()=='0::'+cg and Path('/sys/fs/cgroup'+cg,'memory.swap.max').read_text().strip()=='0','SCOPE');mark('admission');w.preinstall();w.verify_sandbox();arc=ROOT/'qa/evidence'/('a04-owner-'+nonce)/'decisions.zip';blob=arc.read_bytes();files=dd.unpack(blob,pin);w.need(all(src==(ROOT/'de-client/conversation'/n).read_bytes() for n,src in files.items()),'SOURCE_PIN');ver=sp.check_output([str(NODE),'--version'],env=w.ENV).decode().strip();w.need(ver=='v24.14.1','NODE_PIN');report.update(node=ver,package=pin)
    if mode=='preflight':return dict(status='A04_OFFLINE_PREREQUISITES_ONLY',**report)
    import publish,people
    publish.isolated();mark('base_install');digest,b,pub=publish.deploy();owner=w.publish_snapshot(digest,b);w.need(owner==OWN and pub['apply_count']==1,'BASE_INSTALL');report.update(base=digest,base_archives={k:b[k] for k in ('runtime_sha256','employee_sha256')},base_cli=pub['cli_version'],base_install_count=pub['apply_count'])
    mark('im_and_approval');STATE.mkdir(mode=0o700);os.chown(STATE,w.UID,65534)
    with people.company() as im:
        names=im.names();w.need(names[OWN]==names[PEER] and bool(names[OWN]),'NOT_NAMESAKES');rs=im.rooms;mgr=rs[OWN];aud={rs[x]:x for x in (REQ,PEER)};w.need(len({*aud,mgr,im.group})==4,'ROOMS');dev,token=w.enrolled(im,b['target']);ctl=dd.DecisionDelivery(Path('/var/lib/decision-approval.sqlite'),w.STORE/'current',pub,blob,pin,mgr,aud,SLOT);approver=Principal('A','a04-publisher','publisher');deployer=Principal('A','a04-deployer','deployer')
        try:ctl.deploy(deployer,ctl.digest)
        except Refused as e:w.need(str(e)=='NOT_APPROVED' and not SLOT.exists(),'APPROVAL_GATE')
        else:raise ValueError('UNAPPROVED')
        ctl.approve(approver,ctl.digest);receipt=ctl.deploy(deployer,ctl.digest);w.need(receipt==ctl.deploy(deployer,ctl.digest)==ctl.db.view(approver,EMP)['last_receipt'],'DELIVERY');report.update(delivery=receipt,rooms=rs,group=im.group,device=dev,same_name={k:names[k] for k in (OWN,PEER)})
        adm="import os,socket;from pathlib import Path as P;assert os.geteuid()==61124 and [n for _,n in socket.if_nameindex()]==['lo'] and not any(P(x).exists() for x in ['/de-data','/de-deployment','/mnt/d','/opt/weyai-de/running','/tmp/a02-project','/root/.nvm']) and os.statvfs('/adapter').f_flag&os.ST_RDONLY;print('LIMITED')";w.need(sp.check_output([*cmd(),'/usr/bin/python3','-IB','-c',adm],env=w.ENV,umask=0o022).strip()==b'LIMITED','SANDBOX')
        def views(people=(REQ,PEER,OWN)):
            result={}
            for who,room in [(x,rs[x]) for x in people]+[(VIEW,im.group)]:
                seen=im.view(who,room);w.need(seen==im.sql(room),'MEMBER_SQL');result[who]=seen
            return result
        w.need(not any(views().values()),'FRESH');mark('parallel_discussions');events=[];report['events']=events
        with running(im.port,dev,token) as p:
            ready=w.event(p,'ready',30);w.need(ready['employee']==EMP and ready['computer']==dev,'INITIAL_ID');report['assignment']=ready['assignment'];orig=[];qs=[]
            for i,(who,text) in enumerate([(REQ,'本周销售总计，退款怎么处理？'),(PEER,'本周销售分区域，退款怎么处理？')]):
                mid=im.post(who,rs[who],text);orig.append(mid);events.append(action(p,mid,rs[who],'asked',i+1));q=im.sql(mgr)[-1];w.need(q['author']==EMP and q['quote'] is None and ('区域' if i else '总计') in q['body'],'OWNER_QUESTION');qs.append(q['id'])
            mark('namesake_and_ambiguous');fake=im.post(PEER,rs[PEER],'扣除');events.append(action(p,fake,rs[PEER],'ignore',2));unc=im.post(OWN,mgr,'扣除');events.append(action(p,unc,mgr,'clarify',2));v=views();w.need(all(not any(m['author']==EMP for m in v[k]) for k in (REQ,PEER,VIEW)) and len(v[OWN])==4 and v[OWN][-1]['body']==ASK and v[OWN][-1]['quote']==unc,'MID_VISIBILITY');denials=[im.blocked(VIEW,mgr),im.blocked(PEER,rs[REQ]),im.blocked(REQ,rs[PEER])];w.need(denials==[404]*3,'DM_ACL');mid=dict(views=v,ledger=discussions(),denials=denials);print('@midpoint '+json.dumps(mid),flush=True)
            mark('quoted_choice');chosen=im.post(OWN,mgr,'扣除',qs[0]);events.append(action(p,chosen,mgr,'delivered',1));after=views();w.need(after[PEER]==v[PEER] and after[VIEW]==[] and after[REQ][:-1]==v[REQ] and after[REQ][-1]['body']==BASIS and after[REQ][-1]['quote']==orig[0] and after[OWN][-1]['body']==ACK and after[OWN][-1]['quote']==chosen,'BAD_DELIVERY');report['after_choice']=after
        # Deterministic delivery window: worker fully stopped. Do not feed its next origin ID via IPC.
        mark('offline_revocation');stale=im.post(OWN,mgr,'扣除',qs[1]);before=im.view(OWN,mgr);w.need(before==im.sql(mgr) and before[-1]['id']==stale and before[-1]['quote']==qs[1],'STALE_NOT_COMMITTED');report['stale_before_remove']=before[-1];im.remove_owner();report['removed_owner_status']=im.blocked(OWN,mgr);w.need(report['removed_owner_status'] in (401,403,404),'OWNER_NOT_REVOKED');
        with running(im.port,dev,token) as p:
            events.append(action(p,stale,mgr,'inactive',1));again=w.event(p,'ready',25);w.need(ready==again,'REASSIGNED');final=views((REQ,PEER));w.need(all(after[k]==v for k,v in final.items()) and before==im.sql(mgr),'STALE_DISCLOSED');ledger=discussions();w.need([r['status'] for r in ledger]==['sent','pending'] and [r['question'] for r in ledger]==qs and [r['origin'] for r in ledger]==orig and ledger[0]['decision']==chosen and ledger[0]['reply']==after[REQ][-1]['id'] and ledger[1]['reply'] is None,'PERSISTENCE');report.update(final_views=final,final_manager_sql=before,ledger=ledger)
    return dict(status='PASS_A04_PRIVATE_DECISION_NATIVE_IM',**report)
if __name__=='__main__':
    try:print('@result '+json.dumps(main(*sys.argv[1:]),ensure_ascii=True),flush=True)
    except Exception as e:
        text=str(e);tag=text if re.fullmatch('[A-Z][A-Z0-9_]{0,80}',text) else type(e).__name__;print('@error '+json.dumps(dict(stage=phase,code=tag,sites=[Path(f.filename).name+':'+str(f.lineno) for f in traceback.extract_tb(e.__traceback__)[-5:]])),flush=True);sys.exit(2)
