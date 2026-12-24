"""Tenant-bound, read-only Repository bridge. Never execute archive code."""
import gzip,hashlib,http.client,io,json,re,tarfile
from pathlib import Path
from urllib.parse import quote,urlencode

ENGINE='0.3.0-rc.2'
MAX=262144
TOOLS=('tool-str-replace-editor','tool-present')


def need(ok,code='REPO_INVALID'):
    if not ok:raise ValueError(code)


def fetch(token,path):
    conn=http.client.HTTPSConnection('kb.weytoken.com',timeout=6)
    try:
        conn.request('GET','/repository/api/v1'+path,headers={'Authorization':'Bearer '+token,'Accept':'*/*'})
        response=conn.getresponse()
        need(response.status not in (401,403),'REPO_AUTH')
        need(response.status!=404,'REPO_UNAVAILABLE')
        need(response.status==200,'REPO_NETWORK')
        data=response.read(MAX+1);need(len(data)<=MAX,'REPO_SIZE')
        if path.endswith('/archive'):
            need(response.getheader('x-weyai-sha256')==hashlib.sha256(data).hexdigest(),'REPO_DIGEST')
            return data
        return json.loads(data)
    except (OSError,http.client.HTTPException,json.JSONDecodeError,UnicodeError):
        raise ValueError('REPO_NETWORK') from None
    finally:conn.close()


def unpack(item,raw):
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(raw)) as gz:plain=gz.read(MAX+1)
        need(len(plain)<=MAX,'REPO_SIZE');files={}
        with tarfile.open(fileobj=io.BytesIO(plain),mode='r:') as archive:
            for f in archive:
                need(f.isfile() and f.name not in files and len(files)<5 and f.size<=32768,'REPO_FORMAT')
                stream=archive.extractfile(f)
                if stream is None:raise ValueError('REPO_FORMAT')
                files[f.name]=stream.read().decode('utf8')
        if item['kind']=='skill':
            name=item['name'];key=name+'/SKILL.md'
            need(set(files)=={key},'REPO_FORMAT');doc=files[key].replace('\r\n','\n')
            need(0<len(doc.encode())<=12288 and '\x00' not in doc and doc.startswith('---\n'),'REPO_FORMAT')
            header,sep,body=doc[4:].partition('\n---\n')
            need(sep and body.strip() and re.findall(r'(?m)^name:[ \t]*(.*)$',header)==[name] and re.search(r'(?m)^description:[ \t]*\S',header),'REPO_FORMAT')
            return dict(document=doc,digest=hashlib.sha256(doc.encode()).hexdigest())
        # This profile permits only a declarative preset for an SDK-shipped tool.
        need({'package/package.json','package/cordis.patch.yml'}<=files.keys()<=
             {'package/package.json','package/cordis.patch.yml','package/LICENSE','package/README.md'},'REPO_FORMAT')
        meta=json.loads(files['package/package.json'])
        need(meta['name']==item['name'] and meta['version']==item['version'] and
             meta['dsh']=={'bundle':{'patch':'./cordis.patch.yml'}} and
             not any(k in meta for k in ('scripts','dependencies','optionalDependencies','main','exports')),'REPO_FORMAT')
        need(meta.get('engines',{}).get('dsh') in (None,ENGINE,'='+ENGINE),'REPO_ENGINE')
        lines=files['package/cordis.patch.yml'].strip().splitlines()
        # Parse a closed subset, never forward YAML or arbitrary module paths to Cordis.
        need(3<=len(lines)<=1+2*len(TOOLS) and len(lines)%2==1 and lines[0]=='- insert:','REPO_FORMAT')
        tools=[]
        for index in range(1,len(lines),2):
            tool=next((t for t in TOOLS if lines[index]=='    - id: '+t),None)
            need(tool and lines[index+1] in ['      name: '+q+'@deepseek-ai/dsh-'+tool+q for q in ('',"'",'"')],'REPO_FORMAT')
            need(tool not in tools,'REPO_CONFLICT')
            tools.append(tool)
        return dict(tool=tools[0]) if len(tools)==1 else dict(tools=tools)
    except (OSError,EOFError,tarfile.TarError,UnicodeError,KeyError,TypeError,AttributeError,json.JSONDecodeError):
        raise ValueError('REPO_FORMAT') from None


def validate(ref):
    need(type(ref) is dict and set(ref)=={'kind','name','version','sha256'} and all(type(v) is str for v in ref.values()))
    need(ref['kind'] in ('plugin','skill'))
    pattern=r'[a-z0-9]+(?:-[a-z0-9]+)*' if ref['kind']=='skill' else r'(?:@[a-z0-9][a-z0-9._-]*/)?[a-z0-9][a-z0-9._-]*'
    need(len(ref['name'])<=(64 if ref['kind']=='skill' else 214) and re.fullmatch(pattern,ref['name']))
    need(re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+(?:-[a-zA-Z0-9.-]+)?',ref['version']) and len(ref['version'])<=64 and re.fullmatch('[a-f0-9]{64}',ref['sha256']))


class Bindings:
    """Only operator intent and organization are durable. Never store the bearer."""
    def __init__(self,org):
        self.org=org
        with org._tx(True) as db:
            db.execute('CREATE TABLE IF NOT EXISTS repo_bindings21(tenant TEXT PRIMARY KEY REFERENCES tenants(org),revision INTEGER NOT NULL,organization TEXT)')

    def read(self,tenant):
        with self.org._tx() as db:
            row=db.execute('SELECT revision,organization FROM repo_bindings21 WHERE tenant=?',(tenant,)).fetchone()
            return tuple(row) if row else (0,None)

    def save(self,tenant,revision,organization):
        need(type(revision) is int and revision>=0)
        with self.org._tx(True) as db:
            need(db.execute('SELECT 1 FROM tenants WHERE org=? AND enabled=1',(tenant,)).fetchone(),'FORBIDDEN')
            db.execute('INSERT OR IGNORE INTO repo_bindings21 VALUES(?,0,NULL)',(tenant,))
            need(db.execute('UPDATE repo_bindings21 SET organization=?,revision=revision+1 WHERE tenant=? AND revision=?',(organization,tenant,revision)).rowcount==1,'STALE')
        return revision+1


class Repository:
    def __init__(self,root=Path('/run/de-repository'),request=fetch):
        self.root=Path(root);self.request=request

    def identity(self,tenant,org,users):
        need(type(tenant) is str and re.fullmatch('[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}',tenant),'REPO_ORG')
        need(type(org) is str and re.fullmatch('[1-9][0-9]*',org),'REPO_ORG')
        path=self.root/(tenant+'.token')
        try:
            need(not path.is_symlink() and path.is_file() and path.stat().st_size<=8192,'REPO_AUTH')
            token=path.read_text(encoding='ascii').strip()
        except (OSError,UnicodeError):raise ValueError('REPO_AUTH') from None
        need(re.fullmatch('[!-~]{1,8192}',token),'REPO_AUTH')
        who=self.request(token,'/me')['identity']
        need(who['scope']=='organization' and type(who['orgId']) is int and str(who['orgId'])==org,'REPO_ORG')
        uid=who.get('userId')
        need(type(uid) is int and uid>0 and str(uid) in users,'REPO_USER')
        return token,str(uid)

    def catalog(self,tenant,org,users,body):
        token,uid=self.identity(tenant,org,users)
        kind=body.get('kind');q=body.get('q','');offset=body.get('offset',0)
        need(set(body)<={'kind','q','offset'} and kind in ('plugin','skill') and type(q) is str and len(q)<=100 and type(offset) is int and 0<=offset<=1000000)
        data=self.request(token,'/catalog?'+urlencode(dict(kind=kind,q=q,offset=offset,limit=10)))
        items=[];need(type(data['total']) is int and 0<=len(data['items'])<=10)
        for obj in data['items']:
            latest=obj['latest'];need(obj['kind']==kind and obj['audience'] in ('organization','public'))
            ref=dict(kind=kind,name=obj['name'],version=latest['version'],sha256=latest['sha256']);validate(ref)
            items.append(dict(ref,title=str(obj['title'])[:100],description=str(obj.get('description',''))[:200],audience=obj['audience'],
                              compatible=latest.get('enginesDsh') in (None,ENGINE,'='+ENGINE) and latest.get('size',0)<=MAX))
        return dict(tenantId=tenant,items=items,total=data['total'])

    def resolve(self,tenant,org,users,refs,*,pinned=()):
        need(type(refs) is list and refs)
        need(len(refs)<=10,'REPO_SIZE')
        for ref in refs:validate(ref)
        need(len({(r['kind'],r['name']) for r in refs})==len(refs),'REPO_CONFLICT')
        need(sum(r['kind']=='skill' for r in refs)<=8,'REPO_SIZE')
        token,uid=self.identity(tenant,org,users);result=[]
        for ref in refs:

            path='/artifacts/'+ref['kind']+'/'+quote(ref['name'],safe='')
            detail=self.request(token,path);latest=detail['latest']
            if ref in pinned:
                latest=next((v for v in detail.get('versions',[]) if v['version']==ref['version']),latest)
            need(detail['name']==ref['name'] and detail['kind']==ref['kind'] and latest['version']==ref['version'] and latest['sha256']==ref['sha256'],'REPO_STALE')
            need(latest.get('enginesDsh') in (None,ENGINE,'='+ENGINE),'REPO_ENGINE')
            need(self.identity(tenant,org,users)==(token,uid),'REPO_AUTH')
            data=self.request(token,path+'/versions/'+ref['version']+'/archive')
            need(len(data)<=MAX and hashlib.sha256(data).hexdigest()==ref['sha256'],'REPO_DIGEST')
            entry=dict(ref,**unpack(ref,data))
            if entry['kind']=='plugin':
                tools=entry.get('tools') or [entry.get('tool')]
                used={t for other in result for t in (other.get('tools') or [other.get('tool')])}
                need(used.isdisjoint(tools),'REPO_CONFLICT')
            result.append(entry)
            need(len(json.dumps(result).encode())<=49152,'REPO_SIZE')
        return result
