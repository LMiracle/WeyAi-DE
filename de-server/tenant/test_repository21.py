import hashlib,io,json,tarfile,tempfile,unittest
from pathlib import Path
from repository21 import Repository,unpack


def package(files):
    buf=io.BytesIO()
    with tarfile.open(fileobj=buf,mode='w:gz') as out:
        for name,raw in files.items():
            h=tarfile.TarInfo(name);h.size=len(raw);out.addfile(h,io.BytesIO(raw))
    return buf.getvalue()


class RepoTests(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.root/'tenant.token').write_text('fixture')
        self.item=dict(kind='skill',name='weekly-report',version='1.0.0')
        self.doc=b'---\nname: weekly-report\ndescription: Reports\n---\nPerform QA.'
        self.raw=package({'weekly-report/SKILL.md':self.doc})
        self.item['sha256']=hashlib.sha256(self.raw).hexdigest();self.org=7
        self.calls=[];self.repo=Repository(self.root,self.request)
    def request(self,token,path):
        self.calls.append(path);self.assertEqual(token,'fixture')
        if path=='/me':return dict(identity=dict(scope='organization',userId=101,orgId=self.org))
        if path.endswith('/archive'):return self.raw
        record=dict(kind='skill',name='weekly-report',audience='organization',title='Weekly',latest=dict(version='1.0.0',sha256=self.item['sha256']))
        return dict(items=[record],total=1) if path.startswith('/catalog?') else record
    def test_isolation(self):
        with self.assertRaisesRegex(ValueError,'REPO_ORG'):self.repo.catalog('tenant','8',{'101'},{})
        self.assertEqual(self.calls,['/me'])
        with self.assertRaisesRegex(ValueError,'REPO_AUTH'):self.repo.catalog('other','7',{'101'},{})
    def test_same_org_unmapped_user_is_not_authorized(self):
        with self.assertRaisesRegex(ValueError,'REPO_USER'):
            self.repo.catalog('tenant','7',{'104'},dict(kind='skill'))
        self.assertEqual(self.calls,['/me'])
        for uid in (None,True,0,-1,'101'):
            lookup=Repository(self.root,lambda *_:dict(identity=dict(scope='organization',orgId=7,userId=uid)))
            with self.assertRaisesRegex(ValueError,'REPO_USER'):lookup.identity('tenant','7',{'101'})

    def test_delivery(self):
        result=self.repo.catalog('tenant','7',{'101'},dict(kind='skill'))
        self.assertEqual(result['items'][0]['name'],'weekly-report');self.assertNotIn('fixture',json.dumps(result))
        self.assertEqual(self.repo.resolve('tenant','7',{'101'},[self.item])[0]['document'],self.doc.decode())
        self.org=8
        with self.assertRaisesRegex(ValueError,'REPO_ORG'):self.repo.resolve('tenant','7',{'101'},[self.item])
    def test_invalid(self):
        for item in (dict(self.item,url='https://invalid'),dict(self.item,name='../x'),dict(self.item,sha256='0'*64)):
            with self.assertRaises(ValueError):self.repo.resolve('tenant','7',{'101'},[item])
        self.raw+=b'x'
        with self.assertRaisesRegex(ValueError,'REPO_DIGEST'):self.repo.resolve('tenant','7',{'101'},[self.item])
    def test_multiple_and_conflicts(self):
        item=dict(self.item,name='daily-report',sha256='b'*64)
        calls=[]
        def request(token,path):
            calls.append(path)
            if path=='/me':return dict(identity=dict(scope='organization',userId=101,orgId=7))
            if path.endswith('/archive'):return raw[path.split('/')[3]]
            ref=next(x for x in refs if x['name']==path.split('/')[-1]);return dict(ref,latest=ref)
        refs=[self.item,item];raw={x['name']:package({x['name']+'/SKILL.md':self.doc.replace(b'weekly-report',x['name'].encode())}) for x in refs}
        for ref in refs:ref['sha256']=hashlib.sha256(raw[ref['name']]).hexdigest()
        repo=Repository(self.root,request)
        self.assertEqual(len(repo.resolve('tenant','7',{'101'},refs)),2)
        with self.assertRaisesRegex(ValueError,'REPO_CONFLICT'):repo.resolve('tenant','7',{'101'},[item,item])
        with self.assertRaisesRegex(ValueError,'REPO_SIZE'):repo.resolve('tenant','7',{'101'},refs*6)

    def test_binding(self):
        from org16 import Org
        from repository21 import Bindings
        org=Org(self.root/'org.db','a'*36)
        tenant=org.dispatch('a'*36,'createTenant',dict(name='QA'))['id']
        bindings=Bindings(org);self.assertEqual(bindings.read(tenant), (0,None))
        self.assertEqual(bindings.save(tenant,0,'7'),1)
        self.assertEqual(Bindings(org).read(tenant),(1,'7'))
        with self.assertRaisesRegex(ValueError,'STALE'):bindings.save(tenant,0,'8')
        self.assertEqual(bindings.save(tenant,1,None),2)
        self.assertEqual(bindings.read(tenant),(2,None))

    def test_composite_preset(self):
        item=dict(kind='plugin',name='office-kit',version='1.0.0')
        meta:dict=dict(name='office-kit',version='1.0.0',dsh=dict(bundle=dict(patch='./cordis.patch.yml')))
        def parse(tools,extra=b''):
            rows=''.join('    - id: '+tool+'\n      name: "@deepseek-ai/dsh-'+tool+'"\n' for tool in tools)
            return unpack(item,package({'package/package.json':json.dumps(meta).encode(),
                       'package/cordis.patch.yml':('- insert:\n'+rows).encode()+extra}))
        both=['tool-str-replace-editor','tool-present']
        self.assertEqual(parse(both),dict(tools=both))
        for names in ([],['tool-present']*2,['tool-web'],['tool-bash'],['tool-subagent'],['tool-present','tool-bash']):
            with self.assertRaises(ValueError):parse(names)
        with self.assertRaises(ValueError):parse(both,b'      config: {}')
        meta['scripts']={'postinstall':'forbidden'}
        with self.assertRaises(ValueError):parse(both)

    def test_packages(self):
        for files in ({'../SKILL.md':self.doc},{'weekly-report/run.sh':b'x','weekly-report/SKILL.md':self.doc},{'weekly-report/SKILL.md':b'bad'}):
            with self.assertRaises(ValueError):unpack(self.item,package(files))
        item=dict(kind='plugin',name='acme',version='1.0.0')
        meta=dict(name='acme',version='1.0.0',dsh=dict(bundle=dict(patch='./cordis.patch.yml')))
        files={'package/package.json':json.dumps(meta).encode(),'package/cordis.patch.yml':b'- insert:\n    - id: tool-str-replace-editor\n      name: @deepseek-ai/dsh-tool-str-replace-editor\n'}
        self.assertEqual(unpack(item,package(files))['tool'],'tool-str-replace-editor')
        files['package/evil.js']=b'x'
        with self.assertRaises(ValueError):unpack(item,package(files))
