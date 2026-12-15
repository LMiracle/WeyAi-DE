"""Independent D4 guard gate. No browser business replay or provider outside this session."""
from pathlib import Path
from contextlib import ExitStack
import json,os,re,secrets,subprocess as sp,sys,tempfile,time,unittest
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
sys.path[:0]=[str(ROOT/'qa/verification'),str(ROOT/'de-server/team')]
import ledger,launch as app
from runtime_gate import RuntimeGate
from sales_member import entry
from control import Trial,Targets

KEY='team.commit-window.v2'

def check(condition,code):
    if not condition:raise ValueError(code)


def exercise(rec,dest):
    t=app.t
    nonce=secrets.token_hex(8);org='windows-chat-'+nonce;actor=app.ACTOR
    unit='weyai-tenant-runtime-'+nonce+'.scope'
    wsl=[str(Path(os.environ['SystemRoot'])/'System32/wsl.exe'),'-d','Ubuntu-22.04']
    root=wsl+['-u','root','--cd',str(ROOT),'--exec',*t.WSL_ENV]
    user=wsl+['-u',t.USER,'--cd','/','--exec']
    bases={};peer=None;tmp=None;cleanup=rec['cleanup']
    try:
        for emp in app.payload.HOSTS:app.payload.read(emp)
        check(sp.check_output(user+['/usr/bin/id','-u'],timeout=15).strip()==b'65534','WSL_ACCOUNT')
        with app.model.local() as local:
            for emp in app.payload.HOSTS:
                base=sp.check_output(user+['/usr/bin/mktemp','-d','/tmp/weyde-profile-XXXXXXXXXX'],timeout=12).decode().strip()
                check(re.fullmatch(r'/tmp/weyde-profile-[A-Za-z0-9]{10}',base) and base not in bases.values(),'PRIVATE_DIRECTORY')
                bases[emp]=base
            peer=t.Private(root,unit,app.script_for(bases,nonce,True),rec,lifetime=390)
            try:
                setup=peer.receive(110);rec['stage']='onboard'
                check(set(setup['devices'])==set(bases),'DEVICES')
                with tempfile.TemporaryDirectory(dir=dest,prefix='private-') as tmp,ExitStack() as stack:
                    tmp=Path(tmp);store=app.provision(org,tmp/'control.sqlite',setup['group'])
                    target=Targets(t.USER,bases,peer,org,setup['group']);delivery=t.Delivery(store,target)
                    web,other=[stack.enter_context(entry(peer,rec.setdefault(k,{}),a)) for k,a in [('owner','A-backup'),('peer','A-peer')]]
                    trial=Trial(delivery,setup,actor,web,other);gate=RuntimeGate(delivery)
                    for emp in bases:
                        args=(actor,org,emp);profile=app.payload.draft(emp,setup['group'])
                        profile['name']+='验证'+nonce[-5:]
                        store.save(*args,1,profile);pin=store.freeze(*args,2)['digest']
                        trial.prepare(*args,pin);gate.onboard(*args,seen=pin)
                        until=time.monotonic()+38
                        while not gate.observe(*args,seen=pin).get('im_online'):
                            check(time.monotonic()<until,'NOT_ONLINE');time.sleep(.4)
                    rec['pins']=trial.pins;rec['stage']='conflicts'
                    check(peer.request({'op':'online'})['ready'],'PAIR_REQUIRED')
                    rec['control']=t.read_control(store);rec['calls']=target.calls
                    # Within a conflicts RPC the guest only accepts the matching model completion.
                    q={'op':'conflicts'}
                    for _ in range(20):
                        a=peer.request(q,timeout=48)
                        if a=={'verified':True}:break
                        work=a['work'];check(work['employee']=='A-sales','WRONG_ROLE')
                        result=local.infer(work['messages']);rec['inferences']+=1
                        q=dict(op='model_finish',employee=work['employee'],id=work['id'],answer=result)
                    else:raise ValueError('TURN_BUDGET')
                    rec['stage']='shutdown'
            finally:peer.close()
        cleanup['local_model']=True
    finally:
        cleanup['windows']=tmp is not None and not Path(tmp).exists()
        if peer:
            try:t._check_cleanup(root,unit,rec.get('mount_namespace'));cleanup['scope']=True
            except Exception:cleanup['scope']=False
        removed=[]
        for base in bases.values():
            status=sp.run(user+['/bin/rm','-rf','--',base],capture_output=True,timeout=15)
            removed.append(status.returncode==0 and sp.run(user+['/usr/bin/test','!','-e',base],capture_output=True,timeout=10).returncode==0)
        cleanup['slot']=len(removed)==2 and all(removed)


def verify(r):
    check(r['private_exit']==0 and r['private_result']['status']=='CLEAN','PRIVATE_EXIT')
    check(all(r['cleanup'][k] for k in ('slot','scope','windows','local_model')) and r['owner']['closed'] and r['peer']['closed'],'CLEANUP')
    o=r['private'];s='A-sales';f='A-finance'
    for emp in (s,f):
        check(o['gone'][emp] and o['workers'][emp]['readonly'] and o['ready'][emp]['digest']==r['pins'][emp]==o[emp+'_package']['installed']['config_sha256'],'BINDING')
        check([x['op'] for x in r['calls'] if x['employee']==emp and x['op'] in ('apply','activate') and x.get('ack')]==['apply','activate'],'INSTALL')
    checks=o['guards'];names=['fresh','correction','edit','delete','remove_peer','remove_self']
    check([c['case'] for c in checks]==names,'MATRIX')
    roots=[c['root'] for c in checks];check(len(set(roots))==len(names),'ROOT_REUSE')
    events=o[s+'_events'];turns=[x for x in events if x['stage']=='turn']
    check([x['mid'] for x in turns]==[o['greeting']['root'],*roots] and not turns[0]['calls'],'EXACT_TURNS')
    calls=[]
    for turn in turns[1:]:
        call,=turn['calls'];calls.append(call['id'])
        check(turn['sdk_exit']==0 and turn['model_requests']==2 and not call['is_error'] and call['result']=={'sales':230,'refunds':0,'net':230} and call['data_reads']=={'sales.csv':1,'refunds.csv':1},'EXACT_TOTAL')
    check(len(set(calls))==len(names) and [v['id'] for v in o['models'][s]['results'] if 'selection' in v]==calls,'ONE_TOOL_PER_ROOT')
    check(o['models'][s]['origins']==[o['greeting']['root']]+[mid for mid in roots for _ in range(2)] and not o['models'][f]['origins'] and len(o['models'][s]['origins'])==r['inferences'],'MODEL_ORIGINS')
    check([x['mid'] for x in events if x['stage']=='submit']==roots and [x['mid'] for x in events if x['stage']=='posted']==roots[:1],'SINGLE_POST')
    check(not any(x['stage'] in ('submit','turn','posted') for x in o[f+'_events']),'FINANCE_SILENT')
    check(o['final_guard']['owner_sql_equal'] and o['final_guard']['peer_status'] in (403,404) and o['final_guard']['staff_denied'],'REVOKED')


class Guards(unittest.TestCase):
    def test_installed_draft_conflicts(self):
        sig,_=ledger.fingerprint(ledger.load(ledger.HERE/'gates.json')[KEY]);dest=ledger.RUNS/KEY/sig
        self.assertTrue((dest/'start.json').exists() and not (dest/'result.json').exists())
        r=dict(version=app.VERSION,stage='setup',private={},private_phases=[],cleanup={},inferences=0,remote_calls=0,exit=2)
        try:
            exercise(r,dest);r['stage']='readback';verify(r);r.update(exit=0,stage='verified')
        except Exception as exc:
            r['failure']=app.t.safe(exc);raise
        finally:
            ledger.dump(dest/'guard.json',r)
            ledger.dump(dest/'scene.json',dict(path=(dest/'guard.json').relative_to(ROOT).as_posix(),sha256=ledger.digest(dest/'guard.json'),exit=r['exit'],stage=r['stage'],cleanup=r['cleanup']))

if __name__=='__main__':unittest.main()
