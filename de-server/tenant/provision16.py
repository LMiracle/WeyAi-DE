import json, os, time, re
from urllib.parse import urlsplit
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from fleet16 import Fleet
from provider16 import Provider, MODEL as WEY_MODEL
from store import text, ident


def rates16(body):
    keys=('inputRate','outputRate')
    if not any(k in body for k in keys):return {}
    if not all(type(body.get(k)) is int and 0<=body[k]<=100000000 for k in keys):
        raise ValueError('INVALID_RATE')
    return {k:body[k] for k in keys}


def price16(profile,live):
    # Frozen fen per million tokens. One weighted unit is 10^-8 yuan.
    rates=rates16(profile)
    counts=live.get('tokens')
    if not rates or not any(rates.values()) or not isinstance(counts,dict):return None
    if not all(type(counts.get(k)) is int and counts[k]>=0 for k in ('input','output','missing')):
        return None
    if counts['missing']>live['used']:return None
    amount=counts['input']*rates['inputRate']+counts['output']*rates['outputRate']
    whole,fraction=divmod(amount,100000000)
    return dict(rates,knownYuan=f'{whole}.{fraction:08d}',complete=counts['missing']==0)


def post(base,op,payload,*,timeout=30):
    req=Request(base+'/'+op,json.dumps(payload).encode(),{'Authorization':'Bearer '+os.environ['DE_INTERNAL_TOKEN'],'Content-Type':'application/json'})
    try:
        with urlopen(req,timeout=timeout) as response:
            result=json.load(response)
            if not isinstance(result,dict) or result.get('ok') is False:raise ValueError('REMOTE_FAILURE')
            return result
    except HTTPError as err:
        try:code=json.load(err).get('error')
        except Exception:code=None
        raise ValueError(code if isinstance(code,str) else 'REMOTE_FAILURE') from None
    except OSError:raise ValueError('REMOTE_OFFLINE') from None


CATALOG={'skill:sales-handoff@1.1.0':'销售交接技能 1.1.0（仅本地模型）','skill:sales-handoff@1.0.0':'销售交接技能 1.0.0（仅本地模型）','tool-fs':'工作区文件','tool-fs-search':'文件搜索','tool-todo':'任务清单','tool-bash':'隔离 Bash（仅本地 Qwen3，不与技能混用，可修改工作区）'}

BASE_PLUGINS=('tool-fs','tool-fs-search','tool-todo')
DEFAULT_MODEL='gpt-6.2-sol'

def grant16(tenant,employee,model):
    import subprocess
    try:
        scope=[tenant,employee,model,os.environ['DE_MODEL_REMOTE_URL']]
        p=subprocess.run(['/usr/bin/node','/enterprise/grant16.mjs','seal'],input=json.dumps(dict(scope=scope)).encode(),stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=6,check=True)
        packet=json.loads(p.stdout)
        if type(packet) is not dict or set(packet)!={'iv','data','tag'} or not all(type(v) is str and v for v in packet.values()):
            raise ValueError()
        return packet
    except (KeyError,OSError,ValueError,subprocess.SubprocessError):
        raise ValueError('KEY_UNAVAILABLE') from None

from typing import Callable

class Provision:
    revoke_node: Callable[[dict],dict]
    def __init__(self,data):
        self.models=os.getenv('DE_LOCAL_MODELS','qwen2.5:1.5b').split(',')
        if not self.models or not set(self.models)<={'qwen2.5:1.5b','qwen3:4b'}:raise ValueError('MODEL_CONFIG')
        if os.getenv('DE_REMOTE_ONLY')=='1':
            if not os.getenv('DE_WEYTOKEN_URL'):raise ValueError('MODEL_CONFIG')
            self.models=[]
        self.fleet=Fleet(data/'fleet.sqlite',list(filter(None,os.getenv('DE_SLOTS','').split(','))))

        self.provider=Provider(self.fleet)
        self.pins={}
        self.catalog=CATALOG if os.getenv('DE_DSH16')=='1' else {}
        for index,suffix in enumerate(('', '_2')):
            tenant=os.getenv('DE_MODEL_REMOTE_TENANT'+suffix)
            name=os.getenv('DE_MODEL_REMOTE_NAME'+suffix)
            if tenant is None and name is None:continue
            if not tenant or not name or not re.fullmatch(r'[A-Za-z0-9_.:-]{1,96}',name) or index>=len(self.fleet.slots):
                raise ValueError('MODEL_CONFIG')
            url=self.fleet.slots[index]
            if url in self.pins:raise ValueError('MODEL_CONFIG')
            self.pins[url]=(tenant,'openai/'+name)

    def remote_models(self,tenant):
        models={name for owner,name in self.pins.values() if owner==tenant}
        if self.provider.route():models.add(WEY_MODEL)
        elif os.getenv('DE_WEYTOKEN_URL'):models.discard(WEY_MODEL)
        return sorted(models)

    def workspace_models(self,tenant):
        models=set(self.legacy_workspace_models(tenant))
        if self.provider.route() and self.catalog and (self.fleet.slots or hasattr(self,'allocate_node')):models.add(WEY_MODEL)
        elif os.getenv('DE_WEYTOKEN_URL'):models.discard(WEY_MODEL)
        return sorted(models)

    def legacy_workspace_models(self,tenant):
        # Only worker1 has the dedicated wrapping key in sealed16.yaml.
        if not self.catalog or not self.fleet.slots or os.getenv('DE_MODEL_DELIVERY')!='sealed':return []
        pin=self.pins.get(self.fleet.slots[0])
        if not pin or pin[0]!=tenant:return []
        url=os.getenv('DE_MODEL_REMOTE_URL','')
        try:
            parts=urlsplit(url)
            if (not url.startswith('https://') or not parts.hostname or parts.username is not None or
                parts.query or parts.fragment or parts.port==0 or '\\' in url or any(c.isspace() for c in url)):
                return []
        except ValueError:return []
        return [pin[1]]

    def workspace_slot(self,tenant,profile):
        plugins=profile.get('plugins')
        if (profile.get('dshWorkspace') is not True or profile.get('modelName') not in self.legacy_workspace_models(tenant)
            or not plugins or 'tool-bash' in plugins or any(k not in self.catalog for k in plugins)
            or profile.get('workspaceEndpoint')!=os.getenv('DE_MODEL_REMOTE_URL')):
            raise ValueError('WORKSPACE_DENIED')
        return self.fleet.slots[0]

    def eligible(self,tenant,model):
        if model.startswith('openai/'):
            return {url for url,pin in self.pins.items() if pin==(tenant,model)}
        return {url for url in self.fleet.slots if url not in self.pins or self.pins[url][0]==tenant}

    @staticmethod
    def interrupt_shell(slot):
        if 'tool-bash' in slot['profile'].get('plugins',[]):
            post(slot['url'],'interruptShell',dict(tenant=slot['tenant'],employee=slot['id']))

    def suspend_revoked(self, tenant, active):
        # An IM receipt alone cannot acknowledge a suspended employee.
        failures = []
        for employee in self.fleet.list(tenant):
            if employee['owner'] in active or employee['status'] in ('retired','paused'):
                continue
            key = employee['id']
            slot = self.fleet.get(tenant,key)
            try:
                if slot['profile'].get('nodeId'):
                    self.submit_node(slot,'pause',{})
                    failures.append(key);continue
                if slot['status']=='running':self.interrupt_shell(slot)
                live = post(slot['url'],'state',{})
                if live['status'] in ('idle','retired') and slot['status']=='pending':
                    continue
                if live.get('employee') != key:
                    raise ValueError('DEVICE_MISMATCH')
                post(slot['url'],'pause',{})
                if self.check(slot)['status'] != 'paused':
                    raise ValueError('STATE_MISMATCH')
                self.fleet.change(tenant,key,slot['status'],'paused')
            except (OSError,ValueError,KeyError):
                failures.append(key)
        if failures:
            raise ValueError('REVOCATION_PENDING')

    def pending_models(self):
        with self.fleet.transaction() as db:
            return [dict(row,profile=json.loads(row['profile'])) for row in db.execute("SELECT * FROM slots WHERE modelGrant='pending' AND status!='retired'")]

    def finish_revoke(self,slot):
        if slot['profile'].get('nodeId'):
            if not hasattr(self,'revoke_node'):raise ValueError('NODE_DISABLED')
            return self.revoke_node(slot)
        self.interrupt_shell(slot)
        self.check(slot)
        post(slot['url'],'pause',{})
        if self.check(slot)['status']!='paused':raise ValueError('STATE_MISMATCH')
        self.fleet.model(slot['tenant'],slot['id'],'revoked')
        self.broadcast(slot['tenant'])

    def route(self,t):
        people=[{k:r[k] for k in ('id','name','role')} for r in self.fleet.list(t) if r['status']=='running' and r['modelGrant']=='granted']
        return dict(employees=people,contact=people[0]['id'] if people else None)

    def broadcast(self,t):
        route=self.route(t)
        for p in route['employees']:
            slot=self.fleet.get(t,p['id'])
            if slot['profile'].get('nodeId'):continue
            self.check(slot)
            post(slot['url'],'route',route)

    def check(self,slot,*,probe=False):
        result=post(slot['url'],'state',{},timeout=2) if probe else post(slot['url'],'state',{})
        if result.get('employee')!=slot['id']:raise ValueError('DEVICE_MISMATCH')
        expected=slot['profile'].get('modelName','qwen2.5:1.5b')
        provider='openai' if expected.startswith('openai/') else 'ollama'
        if result.get('modelName')!=expected.removeprefix('openai/') or result.get('provider')!=provider:raise ValueError('MODEL_MISMATCH')
        if any(result.get(k)!=slot['profile'].get(k,0) for k in ('unitFen','budgetFen')):raise ValueError('COST_DRIFT')
        if result.get('skillDigest')!=slot['profile'].get('skillDigest'):raise ValueError('PLUGIN_DRIFT')
        if result.get('skillRevision',0)!=slot['profile'].get('skillRevision',0):raise ValueError('PLUGIN_DRIFT')
        if 'plugins' in slot['profile'] and result.get('plugins')!=slot['profile']['plugins']:raise ValueError('PLUGIN_DRIFT')
        if result.get('dshWorkspace',False) is not slot['profile'].get('dshWorkspace',False):raise ValueError('WORKSPACE_DRIFT')
        if (slot['profile'].get('dshWorkspace') or 'weyEndpoint' in slot['profile']) and result.get('sealed') is not True:raise ValueError('KEY_UNAVAILABLE')
        if provider=='openai' and os.getenv('DE_MODEL_DELIVERY')=='sealed' and slot['url']==self.fleet.slots[0] and not result.get('sealed'):raise ValueError('KEY_UNAVAILABLE')
        return result

    def dispatch(self,actor,op,body,directory,*,repository=None):
        if actor['role']!='admin':raise ValueError('FORBIDDEN')
        t=actor['tenant'];im=os.environ['DE_IM_URL'];fleet=self.fleet
        if op=='onboard':
            node=body.pop('nodeId',None)
            request_id=body.pop('requestId',None)
            if (node is None)!=(request_id is None):raise ValueError('INVALID_REQUEST')
            expected_url=body.pop('expectedBaseUrl',None)
            supplied='apiKey' in body
            api_key=body.pop('apiKey',None)
            body=body.copy()
            workspace=body.pop('dshWorkspace',False)
            if type(workspace) is not bool:raise ValueError('INVALID_REQUEST')
            if not {'name','role','owner'}<=body.keys() or body.keys()-{'name','role','owner','limit','agent','soul','memory','rules','modelName','unitFen','budgetFen','inputRate','outputRate','plugins'}:raise ValueError('INVALID_REQUEST')
            body.pop('limit',None)  # tolerate old clients, never persist a count ceiling
            model=body.get('modelName',DEFAULT_MODEL)
            if model==DEFAULT_MODEL:model='openai/'+model
            wey=model==WEY_MODEL and bool(self.provider.route())
            if supplied and not wey:raise ValueError('INVALID_REQUEST')
            if model not in self.models+self.remote_models(t):raise ValueError('MODEL_DENIED')
            body['modelName']=model
            plugins=body.pop('plugins',[])
            if type(plugins) is not list or any(type(k)!=str or k not in self.catalog for k in plugins) or len(set(plugins))!=len(plugins):raise ValueError('PLUGIN_DENIED')
            if not self.catalog:raise ValueError('PLUGIN_DENIED')
            if 'tool-bash' in plugins and (plugins!=['tool-bash'] or workspace or model!='qwen3:4b'):raise ValueError('PLUGIN_DENIED')
            # Fixed tools are provisioned but dormant on a text-only remote seat.
            # Never infer permission to send private work from the default model.
            if model.startswith('openai/') and plugins and (not workspace or any(k.startswith('skill:') for k in plugins)):raise ValueError('LOCAL_PLUGINS_ONLY')
            plugins=sorted(set(plugins).union(BASE_PLUGINS))
            if sum(k.startswith('skill:') for k in plugins)>1:raise ValueError('PLUGIN_DENIED')
            rates=rates16(body)
            unit,budget=body.get('unitFen',0),body.get('budgetFen',0)
            if not (type(unit) is int and type(budget) is int and 0<=unit<=1000000 and
                    0<=budget<=100000000 and bool(unit)==bool(budget)):raise ValueError('INVALID_COST')
            owner=ident(body['owner'])
            if not any(m['id']==owner and m['active'] for m in directory['members']):raise ValueError('NOT_FOUND')
            profile={k:text(v,48 if k in ('name','role') else 1000,k in ('name','role')).strip() for k,v in body.items() if k not in ('owner','limit','unitFen','budgetFen','inputRate','outputRate')}
            profile.update(rates,plugins=plugins,unitFen=unit,budgetFen=budget)
            if repository:
                if not node:raise ValueError('REPO_DYNAMIC_ONLY')
                if model.startswith('openai/') and not workspace:
                    raise ValueError('LOCAL_PLUGINS_ONLY')
                if any(k.startswith('skill:') for k in plugins) and any(r['kind']=='skill' for r in repository):raise ValueError('REPO_CONFLICT')
                profile['repository']=repository
            if node is not None:
                if not all(type(v) is str and re.fullmatch('[0-9a-f]{32}',v) for v in (node,request_id)):
                    raise ValueError('INVALID_REQUEST')
                if ((model.startswith('openai/') or workspace) and not wey) or 'tool-bash' in plugins:raise ValueError('NODE_MODEL_UNAVAILABLE')
                if wey:
                    profile.update(nodeRecipient=self.provider.execution_recipient(t,node),weyEndpoint=self.provider.route())
                    if expected_url!=profile['weyEndpoint'] and (expected_url is not None or self.provider.managed()):raise ValueError('STALE')
                    if workspace:profile['dshWorkspace']=True
                if not hasattr(self,'allocate_node'):raise ValueError('NODE_DISABLED')
                profile.update(nodeId=node,requestId=request_id,imageId=self.allocate_node(t,node))
                if repository and profile['imageId']!=os.getenv('DE_REPOSITORY_WORKER_IMAGE'):raise ValueError('REPO_WORKER')
                with fleet.transaction() as db:
                    prev=db.execute('SELECT * FROM slots WHERE tenant=? AND url=?',(t,'node:'+node+':'+request_id)).fetchone()
                if prev:
                    if json.loads(prev['profile'])!=profile or prev['owner']!=owner:raise ValueError('REQUEST_CONFLICT')
                    if wey and not self.provider.match_key(t,prev['id'],profile['weyEndpoint'],api_key):raise ValueError('REQUEST_CONFLICT')
                    return dict(id=prev['id'],status=prev['status'])
            if any(x['name']==profile['name'] and x['status']!='retired' for x in fleet.list(t)):raise ValueError('NAME_IN_USE')
            eligible=self.eligible(t,profile['modelName'])
            if wey:
                profile['weyEndpoint']=self.provider.route()
                if expected_url!=profile['weyEndpoint'] and (expected_url is not None or self.provider.managed()):raise ValueError('STALE')
                if workspace:profile['dshWorkspace']=True
                key=self.provider.reserve(t,owner,profile,set(fleet.slots),api_key)
                del api_key
            elif workspace:
                profile.update(dshWorkspace=True,workspaceEndpoint=os.getenv('DE_MODEL_REMOTE_URL'))
                eligible={self.workspace_slot(t,profile)}
            if not wey:key=fleet.reserve(t,owner,profile,eligible)
        else:
            if set(body)!=({'id','revision','packet'} if op=='installSkill' else {'id','revision','skill'} if op=='switchSkill' else {'id','revision'} if op=='rotateKey' else {'id'}):raise ValueError('INVALID_REQUEST')
            key=ident(body['id'])
        slot=fleet.get(t,key);url=slot['url'];before=slot['status']
        node=slot['profile'].get('nodeId')
        if node:
            if not hasattr(self,'submit_node'):raise ValueError('NODE_DISABLED')
            if op=='revokeModel':return self.finish_revoke(slot)
            if op=='grantModel':
                if before!='paused' or slot['modelGrant']!='revoked':raise ValueError('STALE')
                if not any(m['id']==slot['owner'] and m['active'] for m in directory['members']):raise ValueError('FORBIDDEN')
                fleet.model(t,key,'granted')
                return dict(modelGrant='granted',status='paused')
            if op in ('pause','resume'):
                if op=='resume' and (slot['modelGrant']!='granted' or not any(m['id']==slot['owner'] and m['active'] for m in directory['members'])):raise ValueError('FORBIDDEN')
                if before!=('running' if op=='pause' else 'paused'):raise ValueError('STALE')
                return self.submit_node(slot,op,{})
            if op not in ('onboard','retry'):raise ValueError('NODE_OPERATION_UNAVAILABLE')
            if self.allocate_node(t,node)!=slot['profile']['imageId']:raise ValueError('NODE_IMAGE_DRIFT')
        workspace=slot['profile'].get('dshWorkspace',False)
        if op in ('switchSkill','installSkill'):
            profile=slot['profile'];skill=body.get('skill','');revision=body['revision']
            if before!='paused' or not self.catalog or 'plugins' not in profile or profile.get('modelName','').startswith('openai/'):raise ValueError('FORBIDDEN')
            if type(skill)!=str or (skill and (skill not in self.catalog or not skill.startswith('skill:'))):raise ValueError('PLUGIN_DENIED')
            if type(revision)!=int or revision!=profile.get('skillRevision',0):raise ValueError('STALE')
            extra={};digest=None
            if op=='installSkill':
                from signed_skill16 import verified
                skill,_,digest=verified(body['packet'],t,key,revision+1)
                extra['packet']=body['packet']
            plugins=sorted([k for k in profile['plugins'] if not k.startswith('skill:')]+([skill] if skill else []))
            if 'tool-bash' in plugins:raise ValueError('FORBIDDEN')
            if plugins==profile['plugins']:raise ValueError('STALE')
            updated=dict(profile,plugins=plugins,skillRevision=revision+1)
            updated.pop('skillDigest',None)
            if digest:updated['skillDigest']=digest
            post(url,'switchSkill',dict(tenant=t,employee=key,revision=revision,skill=skill,**extra))
            observed=self.check(dict(slot,profile=updated))
            if observed['status']!='paused':raise ValueError('STATE_MISMATCH')
            fleet.update_skill(t,key,profile,updated)
            return dict(status='paused',plugins=plugins,skillRevision=revision+1)
        wey='weyEndpoint' in slot['profile']
        if wey and op in ('onboard','retry','resume','grantModel','rotateKey'):
            if (op=='rotateKey' or not self.catalog or (not node and url not in fleet.slots) or
                slot['profile'].get('modelName')!=WEY_MODEL or slot['profile'].get('plugins')!=sorted(BASE_PLUGINS)):
                raise ValueError('MODEL_DENIED')
            sealed=self.provider.grant(t,key,slot['profile']['weyEndpoint'])
            if node:sealed=self.provider.node_grant(t,key,slot['profile'],sealed)
        elif workspace and op in ('onboard','retry','resume','grantModel','rotateKey'):
            if op=='rotateKey' or url!=self.workspace_slot(t,slot['profile']):raise ValueError('WORKSPACE_DENIED')
        if op in ('onboard','retry'):
            if before!='pending':raise ValueError('STALE')
            p=slot['profile'].copy();owner=slot['owner']
            for field in ('inputRate','outputRate','nodeId','requestId','imageId','nodeRecipient'):p.pop(field,None)
            model=p.pop('modelName','qwen2.5:1.5b')
            unit,budget=p.pop('unitFen',0),p.pop('budgetFen',0)
            if not wey and ((not node and url not in self.eligible(t,model)) or model not in self.models+self.remote_models(t)):raise ValueError('MODEL_DENIED')
            if not any(m['id']==owner and m['active'] for m in directory['members']):raise ValueError('NOT_FOUND')
            extras={}
            if 'repository' in p:extras['repository']=p.pop('repository')
            if 'plugins' in p:extras['plugins']=p.pop('plugins')
            if wey:
                extras['weyEndpoint']=p.pop('weyEndpoint')
                extras.update(weyToken=True,sealedGrant=sealed)
            elif model.startswith('openai/') and os.getenv('DE_MODEL_DELIVERY')=='sealed' and url==self.fleet.slots[0]:
                extras['sealedGrant']=grant16(t,key,model)
            if workspace:
                if not extras.get('sealedGrant'):raise ValueError('KEY_UNAVAILABLE')
                extras['dshWorkspace']=p.pop('dshWorkspace')
                p.pop('workspaceEndpoint',None)
            binding=post(im,'enroll',dict(tenant=t,employee=key,name=p['name'],role=p['role'],owner=owner,resident=True))
            if not re.fullmatch('[a-f0-9]{64}',binding.get('renewalKey','')) or binding.get('workspace')!=t or {'plugins','sealedGrant','dshWorkspace','weyToken','weyEndpoint','apiKey','fingerprint','repository'} & binding.keys():raise ValueError('BINDING')
            route=self.route(t);route['employees'].append(dict(id=key,name=p['name'],role=p['role']))
            route['contact']=route['contact'] or key
            boot=dict(binding,**extras,tenant=t,employee=key,owner=owner,profile=p,modelName=model,unitFen=unit,budgetFen=budget,expires=None,**route)
            if node:return self.submit_node(slot,'activate',boot)
            post(url,'activate',boot)
            after='running'
        else:
            if before not in ('running','paused'):raise ValueError('STALE')
            if op=='revokeModel':
                fleet.model(t,key,'pending')
                try:self.finish_revoke(slot)
                except (ValueError,OSError,KeyError):
                    if fleet.get(t,key)['modelGrant']=='pending':raise ValueError('REVOCATION_PENDING') from None
                    raise
                return dict(modelGrant='revoked',status='paused')
            if op=='resume' and slot['modelGrant']!='granted':raise ValueError('FORBIDDEN')
            if op in ('pause','retire'):self.interrupt_shell(slot)
            live=self.check(slot)
            if op=='rotateKey':
                if slot['modelGrant']!='revoked' or live['status']!='paused' or live['provider']!='openai':
                    raise ValueError('FORBIDDEN')
                revision=body['revision']
                if type(revision) is not int or live.get('keyRevision')!=revision:raise ValueError('STALE')
                if not live.get('standby'):raise ValueError('KEY_UNAVAILABLE')
                post(url,'rotateKey',dict(tenant=t,employee=key,revision=revision))
                observed=self.check(slot)
                if observed['status']!='paused' or observed.get('keyRevision')!=revision+1:raise ValueError('STATE_MISMATCH')
                return dict(keyRevision=revision+1,status='paused')
            if op=='grantModel':
                if live['status']!='paused':raise ValueError('STALE')
                fleet.model(t,key,'granted')
                return dict(modelGrant='granted',status='paused')
            if op=='inspect':
                public={k:v for k,v in live.items() if k not in ('apiKey','fingerprint','sealedGrant','keyPin','token','boot','renewalKey')}
                return dict(public,modelGrant=slot['modelGrant'],tokenPrice=price16(slot['profile'],live))
            if op=='retire':
                post(url,'pause',{})
                post(im,'retire',dict(tenant=t,employee=key))
                if post(url,'retire',{}).get('status')!='retired':raise ValueError('RETIRE_UNKNOWN')
                after='retired'
            elif op in ('pause','resume'):
                if op=='resume' and not any(m['id']==slot['owner'] and m['active'] for m in directory['members']):raise ValueError('NOT_FOUND')
                if op=='resume' and live.get('leaseExpired'):
                    if live['status']!='paused':raise ValueError('STALE')
                    p=slot['profile']
                    binding=post(im,'enroll',dict(tenant=t,employee=key,name=p['name'],role=p['role'],owner=slot['owner']))
                    renewed=post(url,'renewLease',dict(binding,tenant=t,employee=key,owner=slot['owner'],expires=int(time.time())+86400))
                    if renewed.get('status')!='paused' or renewed.get('leaseExpired') is not False:raise ValueError('STATE_MISMATCH')
                post(url,op,{})
                after='paused' if op=='pause' else 'running'
            else:raise ValueError('INVALID_OPERATION')
        if after!='retired' and self.check(slot)['status']!=after:raise ValueError('STATE_MISMATCH')
        fleet.change(t,key,before,after)
        self.broadcast(t)
        return dict(id=key,status=after)
