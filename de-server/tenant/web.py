"""Local operator session adapter. Identity is fixed by the launcher, never selected by HTTP."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from http.cookies import SimpleCookie
from pathlib import Path
import json,re,secrets,sqlite3,threading,time
from store import Problem,need

BASE=Path(__file__).resolve().parent
ID=r'[A-Za-z0-9][A-Za-z0-9_.-]{0,79}'
ROUTE=re.compile(rf'/api/tenants/({ID})(?:/employees/({ID})(?:/(freeze|deploy|group-check|install-check|activate|onboard|pair-check|replace-container|retire|retire-check|presence|chat|candidate/([0-9a-f]{{64}})(/package)?))?)?')

def make_server(store,actor,port,*,delivery=None,docker_status_reader=None,group_channel=None,handoff=None,local_trial=None):
    if delivery is None:
        from tenant_delivery import Delivery
        delivery=Delivery(store)
    from runtime_gate import RuntimeGate
    from tenant_departure import DepartureControl
    from group_control import GroupControl
    groups=GroupControl(delivery,group_channel)
    from group_routing import GroupRouting
    routing=GroupRouting(store)
    runtime=RuntimeGate(delivery);departure=DepartureControl(delivery,docker_status_reader=docker_status_reader)
    now=time.monotonic(); lock=threading.Lock();grant=secrets.token_urlsafe(32);state={'grant':grant,'until':now+90,'session':None,'expires':0};cookie_name='weyde_tenant_'+secrets.token_hex(8)
    class H(BaseHTTPRequestHandler):
        def log_message(self,*a):pass
        def setup(self):super().setup();self.connection.settimeout(8)
        def reply(self,status,data,mime='application/json; charset=utf-8',cookie=None,download=False):
            raw=data if isinstance(data,bytes) else json.dumps(data,ensure_ascii=False).encode();self.send_response(status)
            for k,v in [('Content-Type',mime),('Content-Length',str(len(raw))),('Cache-Control','no-store'),('X-Content-Type-Options','nosniff'),('Referrer-Policy','no-referrer'),('Content-Security-Policy',"default-src 'none'; style-src 'self'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")]:self.send_header(k,v)
            if cookie:self.send_header('Set-Cookie',cookie)
            if download:
                filename='onboarding-profile.zip' if mime=='application/zip' else 'onboarding-config.json'
                self.send_header('Content-Disposition',f'attachment; filename="{filename}"')
            self.end_headers();self.wfile.write(raw)
        def body(self):
            lens=self.headers.get_all('Content-Length',[]);need(not self.headers.get_all('Transfer-Encoding') and len(lens)==1 and re.fullmatch(r'[1-9][0-9]{0,5}',lens[0]) and int(lens[0])<=192000 and self.headers.get_content_type()=='application/json',400,'INVALID_BODY')
            def unique(kv):need(len(dict(kv))==len(kv),400,'INVALID_BODY');return dict(kv)
            b=json.loads(self.rfile.read(int(lens[0])),object_pairs_hook=unique);need(type(b) is dict,400,'INVALID_BODY');return b
        def route(self):
            host='127.0.0.1:'+str(self.server.server_port);need(self.headers.get_all('Host')==[host],403,'ORIGIN');write=self.command=='POST'
            if write:need(self.headers.get_all('Origin')==['http://'+host] and self.headers.get('Sec-Fetch-Site','same-origin')=='same-origin',403,'ORIGIN')
            if not write and self.path.split('?',1)[0] in ('/handoff','/handoff.js'):
                is_js=self.path.split('?',1)[0]=='/handoff.js';return self.reply(200,(BASE/('handoff.js' if is_js else 'handoff.html')).read_bytes(),('text/javascript' if is_js else 'text/html')+'; charset=utf-8')
            if not write and (self.path in ('/','/app.js','/app.css','/group-routing.js') or self.path.split('?',1)[0]=='/group-routing'):
                n,typ={'/':('index.html','text/html'),'/app.js':('app.js','text/javascript'),'/app.css':('app.css','text/css'),'/group-routing.js':('group-routing.js','text/javascript'),'/group-routing':('group-routing.html','text/html')}[self.path.split('?',1)[0]];raw=(BASE/n).read_bytes()
                if local_trial and hasattr(local_trial,'trial_asset'):raw=local_trial.trial_asset(n,raw)
                return self.reply(200,raw,typ+'; charset=utf-8')
            if write and self.path=='/api/session':
                b=self.body();need(set(b)=={'grant'} and type(b['grant']) is str and re.fullmatch('[A-Za-z0-9_-]{43}',b['grant']),401,'SIGN_IN')
                with lock:
                    need(state['grant'] and time.monotonic()<state['until'] and secrets.compare_digest(state['grant'],b['grant']),401,'SIGN_IN');s=secrets.token_urlsafe(32);state.update(grant=None,session=s,expires=time.monotonic()+3600)
                return self.reply(200,{'ok':True},cookie=f'{cookie_name}={s}; Path=/; HttpOnly; SameSite=Strict; Max-Age=3600')
            cookies=SimpleCookie();cookies.load(self.headers.get('Cookie',''));item=cookies.get(cookie_name);value=item.value if item else ''
            with lock:need(state['session'] and time.monotonic()<state['expires'] and re.fullmatch('[A-Za-z0-9_-]{43}',value) and secrets.compare_digest(value,state['session']),401,'SIGN_IN')
            if not write and self.path=='/api/tenants':return self.reply(200,{'actor':actor,'tenants':store.orgs(actor)})
            if local_trial is not None and hasattr(local_trial,'maintenance'):
                ctrl=re.fullmatch(rf'/api/tenants/({ID})/employees/({ID})/maintenance/([a-f0-9]{{64}})(?:/(pause|resume|upgrade|rollback))?',self.path)
                if ctrl:
                    org,employee,pin,action=ctrl.groups();need(write==bool(action),405,'METHOD')
                    result=local_trial.maintenance(actor,org,employee,pin,action,self.body() if write else None)
                    return self.reply(200,result)
            if write and local_trial is not None:
                trial=re.fullmatch(rf'/api/tenants/({ID})/employees/({ID})/trial-prepare',self.path)
                if trial:
                    b=self.body();need(set(b)=={'digest'},400,'INVALID_BODY');return self.reply(200,local_trial.prepare(actor,*trial.groups(),b['digest']))
            hm=re.fullmatch(rf'/api/tenants/({ID})/employees/({ID})/handoff(?:/(preview|cancel|confirm|check))?',self.path)
            if hm:
                org,emp,action=hm.groups();need(handoff is not None,404,'NOT_FOUND');need(write==bool(action),405,'METHOD')
                if not action:return self.reply(200,handoff.overview(actor,org,emp))
                fn={'preview':handoff.preview,'cancel':handoff.cancel,'confirm':handoff.confirm,'check':handoff.check}[action];return self.reply(200,fn(actor,org,emp,self.body()))
            gr=re.fullmatch(rf'/api/tenants/({ID})/group-routing/({ID})(?:/(freeze|frozen/([a-f0-9]{{64}})))?',self.path)
            if gr:
                org,room,action,pin=gr.groups()
                if not action:return self.reply(200,routing.save(actor,org,room,self.body()) if write else routing.read(actor,org,room))
                if pin:need(not write,405,'METHOD');return self.reply(200,routing.candidate(actor,org,room,pin))
                need(write,405,'METHOD');return self.reply(200,routing.freeze(actor,org,room,self.body()))
            other_member=bool(local_trial and hasattr(local_trial,'peer_entry') and re.fullmatch(r'/api/tenants/[^/?]+/employees/[^/?]+/chat-peer/[0-9a-f]{64}',self.path))
            runtime_path=re.fullmatch(r'(/api/tenants/[^/?]+/employees/[^/?]+/(?:presence|chat))/([0-9a-f]{64})',self.path.replace('/chat-peer/','/chat/') if other_member else self.path)
            runtime_pin=runtime_path[2] if runtime_path else None
            m=ROUTE.fullmatch(runtime_path[1] if runtime_path else self.path);need(m,404,'NOT_FOUND');org,employee,op,sha,package=m.groups()
            need(op not in ('presence','chat') or runtime_pin,404,'NOT_FOUND')
            if not employee and not write:return self.reply(200,store.overview(actor,org))
            need(employee,405,'METHOD')
            if not write and not op:
                v=store.detail(actor,org,employee);v['trial_ready_to_prepare']=bool(local_trial and local_trial.available(actor,org,employee,v));v['handoff_available']=bool(handoff and handoff.enabled(org,employee) and 'freeze_review' in v);v['delivery']=delivery.status(actor,org,employee);v['group_status']=store.group_status(v,v['delivery']);v['can_check_membership']=groups.available(actor,org,employee,v['digest'],v['revision']);v['last_heartbeat_check_at']=runtime.last_health(actor,org,employee,v['digest']);v['activation']=runtime.activation_state(actor,org,employee,v['digest']);v['departure']=departure.preview(actor,org,employee);v['docker']=None if v['unavailable_resources'] else delivery.docker.describe(actor,org,employee,v['digest']);return self.reply(200,v)
            if op in ('retire','retire-check'):
                need(write,405,'METHOD');b=self.body()
                if op=='retire':result=departure.retire(actor,org,employee,b)
                else:
                    if set(b)=={'request_id'}:result=departure.reconcile_original(actor,org,employee,b['request_id'])
                    elif set(b)=={'snapshot'}:result=departure.reconcile_docker(actor,org,employee,b['snapshot'])
                    else:
                        need(set(b)=={'deployment'},400,'INVALID_BODY');result=departure.reconcile(actor,org,employee,b['deployment'])
                return self.reply(200 if result['state']=='departed' else 202,result)
            if op=='replace-container':
                need(write,405,'METHOD');b=self.body();need(set(b)=={'digest','container_id'},400,'INVALID_BODY')
                return self.reply(202,delivery.docker.replace(actor,org,employee,b['digest'],b['container_id']))
            if op=='pair-check':
                need(write,405,'METHOD');b=self.body();need(set(b)=={'digest'},400,'INVALID_BODY')
                return self.reply(200,runtime.pairing.run(actor,org,employee,b['digest'],inspect=True))
            if op in ('activate','onboard'):
                need(write,405,'METHOD');b=self.body();need(set(b)=={'digest'},400,'INVALID_BODY');action=runtime.onboard if op=='onboard' else runtime.activate
                return self.reply(202,action(actor,org,employee,seen=b['digest']))
            if op in ('presence','chat'):
                need(not write,405,'METHOD');nav=op=='chat';v=runtime.observe(actor,org,employee,navigation=nav,seen=runtime_pin)
                if not nav:return self.reply(200,v)
                need(v.get('chat_available') is True,409,'IM_NOT_READY')
                enter=(local_trial.peer_entry if other_member else local_trial.member_entry) if local_trial else None
                dest=enter(org,employee,runtime_pin,v['url']) if enter else v['url']
                self.send_response(303);self.send_header('Location',dest);self.send_header('Cache-Control','no-store');self.send_header('Referrer-Policy','no-referrer');self.send_header('Content-Length','0');self.end_headers();return
            if op=='group-check':
                need(write,405,'METHOD');return self.reply(200,groups.check(actor,org,employee,self.body()))
            if op=='install-check':
                need(write,405,'METHOD');b=self.body();need(set(b)=={'revision','digest'},400,'INVALID_BODY')
                return self.reply(200,delivery.reconcile_install(actor,org,employee,b['revision'],b['digest']))
            if write and op=='deploy':
                b=self.body();need(set(b)=={'digest'},400,'INVALID_BODY');return self.reply(200,delivery.deploy(actor,org,employee,b['digest']))
            if not write and sha:
                if package:return self.reply(200,store.package(actor,org,employee,sha),'application/zip',download=True)
                return self.reply(200,store.candidate(actor,org,employee,sha),download=True)
            need(write and not sha,405,'METHOD');b=self.body()
            if not op:
                need(set(b) in ({'revision','profile'},{'revision','profile','remove_unavailable'}),400,'INVALID_BODY');return self.reply(200,store.save(actor,org,employee,b['revision'],b['profile'],remove_unavailable=b.get('remove_unavailable',[])))
            need(op=='freeze' and set(b)=={'revision'},400,'INVALID_BODY');return self.reply(200,store.freeze(actor,org,employee,b['revision']))
        def handle_route(self):
            try:self.route()
            except Problem as e:self.reply(e.status,{'error':e.code})
            except (ValueError,TypeError,RecursionError,UnicodeError):self.reply(400,{'error':'INVALID_BODY'})
            except (sqlite3.Error,OSError):self.reply(503,{'error':'UNAVAILABLE'})
        do_GET=do_POST=handle_route
    return ThreadingHTTPServer(('127.0.0.1',port),H),grant
