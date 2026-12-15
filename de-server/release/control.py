"""Local admin API adapter. Only an injected, freshly resolved principal is trusted. Transport and enrollment are never supplied by a client."""
import json,re
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from ledger import Refused,need,key
from presence import observe

class Control:
    def __init__(self,ledger,source,target,computer=None):self.ledger=ledger;self.source=source;self.target=target;self.computer=computer
    def configure_owned_employee_upgrade(self,home,state,slot,active,boot,uid,gid,process,anchor,binding,decision):
        from owned_upgrade_worker import OwnedPilotWorker
        owner=OwnedPilotWorker(home,state,slot,active,boot,uid,gid,process,anchor,binding)
        return self.configure_dedicated_package_upgrade(home,owner,decision)
    def configure_dedicated_package_upgrade(self,home,owner,decision):
        from dedicated_upgrade import DedicatedSeat
        seat=DedicatedSeat(home,owner,decision)
        try:return self.configure_employee_upgrade(seat.registration,seat)
        except BaseException:seat.close();raise
    def configure_employee_upgrade(self,registration,seat):
        from employee_upgrade import Upgrade
        candidate=Upgrade(self.ledger,registration,seat)
        self.employee_upgrades=getattr(self,'employee_upgrades',{})|{candidate.scope:candidate}
        return candidate
    def configure_verified_seat_trial(self,lane,channel,registration_digest,decision):
        return self.configure_local_offline_trial(lane,channel,registration_digest,decision,require_install=True,require_retained=True)
    def configure_refusal_recovery(self,lane,channel,registration_digest,decision):
        # Separate bootstrap: retain the *original* approved digest, never stage or dispatch.
        from local_trial_host import LocalObserver
        from offline_upgrade import OfflineTrial
        a=LocalObserver(channel,registration_digest,decision);r=a.r
        need(r['format']=='de-local-observer/2' and r['binding']==self.target.identity() and self.source()['target']['im']==r['room'],'HOST_BINDING')
        self.offline_trial=OfflineTrial(self,lane,r['base'],{k:r[k] for k in ('decision','target','programs','profile','memory')},r['baseline'],a,recovery_only=True)
        return self.offline_trial
    def configure_installed_offline_trial(self,lane,channel,registration_digest,decision):
        return self.configure_local_offline_trial(lane,channel,registration_digest,decision,require_install=True)
    def configure_local_offline_trial(self,lane,channel,registration_digest,decision,*,require_install=False,require_retained=False):
        """Explicit host bootstrap; only an inherited local peer and an independently pinned registration."""
        from local_trial_host import LocalObserver
        adapter=LocalObserver(channel,registration_digest,decision);r=adapter.r
        need(not require_install or r['format']=='de-local-observer/2','INSTALL_PROOF_REQUIRED')
        need(r['binding']==self.target.identity() and self.source()['target']['im']==r['room'],'HOST_BINDING');manifest={k:r[k] for k in ('decision','target','programs','profile','memory')}
        if require_retained:adapter.approved_scope=adapter.read_scope_pin()
        return self.configure_offline_trial(lane,r['base'],manifest,r['baseline'],adapter)
    def configure_offline_trial(self,lane,base_digest,manifest,baseline,adapter):
        # Host bootstrap only. Never enroll program pins, paths or probes over HTTP.
        from offline_upgrade import OfflineTrial
        self.offline_trial=OfflineTrial(self,lane,base_digest,manifest,baseline,adapter)
        return self.offline_trial
    def action(self,p,e,op,digest):
        if op.startswith('upgrade-'):
            gate=getattr(self,'employee_upgrades',{}).get((p.org,e));need(gate is not None,'NOT_FOUND');return gate.action(p,e,op[8:],digest)
        if op in ('offline-review','offline-approve','offline-deploy','offline-reconcile'):
            trial=getattr(self,'offline_trial',None);need(trial is not None,'NOT_FOUND')
            return trial.action(p,e,op.removeprefix('offline-'),digest)
        l=self.ledger;view=l.view(p,e)
        if op=='review':return view
        if op=='presence':return observe(view,self.computer,getattr(self.target,'presence',None)) if self.target.identity()==view['release']['binding'] else {'release':view['digest'],'im_online':None}
        need(p.role==('publisher' if op=='approve' else 'deployer'),'FORBIDDEN');need(type(digest) is str and re.fullmatch('[0-9a-f]{64}',digest) and digest==view['digest'],'STALE')
        current=self.source();need(key(current)==digest and self.target.identity()==current['binding'],'HOST_OR_RELEASE_DRIFT')
        if op=='approve':l.approve(p,e,digest)
        elif op=='deploy':
            action=l.reserve(p,e,digest)
            # A concurrent/repeated request may only observe the registered target; never replay install.
            if action=='send':self.target.install(current,digest)
            facts=self.target.inspect_release(digest);l.record(p,e,digest,facts)
        else:raise Refused('NOT_FOUND')
        return l.view(p,e)

def local_api(control,resolve):
    class Handler(BaseHTTPRequestHandler):
        def setup(self):super().setup();self.connection.settimeout(12)
        def log_message(self,*args):pass
        def resp(self,status,x):
            b=json.dumps(x,ensure_ascii=False).encode();self.send_response(status);self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Cache-Control','no-store');self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)
        def route(self):
            try:
                match=re.fullmatch(r'/v1/employees/([a-zA-Z0-9_-]{1,80})/release(/offline-trial|/employee-upgrade)?(?:/(approve|deploy|presence|reconcile))?',self.path);need(match,'NOT_FOUND');emp,offline,op=match.groups();need(not offline or op!='presence','NOT_FOUND');need(op!='reconcile' or offline,'NOT_FOUND');write=op in ('approve','deploy','reconcile');need(self.command==('POST' if write else 'GET'),'METHOD');tokens=self.headers.get_all('Authorization',[]);need(len(tokens)==1 and tokens[0].startswith('Bearer '),'UNAUTHENTICATED');p=resolve(tokens[0][7:]);need(p is not None,'UNAUTHENTICATED');d=None
                if write:
                    need(self.headers.get_content_type()=='application/json' and not self.headers.get('Transfer-Encoding') and len(self.headers.get_all('Content-Length',[]))==1,'INVALID_BODY');n=int(self.headers['Content-Length']);need(0<n<=512,'INVALID_BODY')
                    def unique(items):need(len(items)==len(dict(items)),'INVALID_BODY');return dict(items)
                    b=json.loads(self.rfile.read(n),object_pairs_hook=unique);need(type(b) is dict and set(b)=={'digest'} and type(b['digest']) is str,'INVALID_BODY');d=b['digest']
                self.resp(200,control.action(p,emp,('upgrade-' if offline=='/employee-upgrade' else 'offline-' if offline else '')+(op or 'review'),d))
            except Refused as ex:
                c=str(ex);self.resp({'NOT_FOUND':404,'METHOD':405,'UNAUTHENTICATED':401,'FORBIDDEN':403,'INVALID_BODY':400}.get(c,409),{'error':c})
            except (ValueError,UnicodeError):self.resp(400,{'error':'INVALID_BODY'})
            except Exception:self.resp(503,{'error':'UNAVAILABLE_RECONCILE_BEFORE_RETRY'})
        do_GET=do_POST=route
    return ThreadingHTTPServer(('127.0.0.1',0),Handler)
