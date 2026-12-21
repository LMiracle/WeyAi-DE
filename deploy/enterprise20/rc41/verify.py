import urllib.request as u,ssl,json,pathlib,sys,time
ctx=ssl.create_default_context(cafile='web/ca')
url='https://127.0.0.1:19443'
def get(path):return u.urlopen(u.Request(url+path,headers={'Host':'de.weytoken.com'}),context=ctx,timeout=20).read()
assert b'/admin/api/' in get('/admin/') and get('/health') and get('/')
session=''
def call(op,**b):
 req=u.Request(url+'/admin/api/'+op,json.dumps(b).encode(),{'Host':'de.weytoken.com','Authorization':'Bearer '+session,'Content-Type':'application/json'});return json.load(u.urlopen(req,context=ctx,timeout=25))
session=call('login',username='admin',password=pathlib.Path('admin.initial').read_text().strip())['session']
mode=sys.argv[1];tenants=call('state')['tenants']
if mode=='register' and not tenants:call('createTenant',name='WeyAi');tenants=call('state')['tenants']
if mode=='web':print('PASS Web, admin login, state');sys.exit()
assert len(tenants)==1 and tenants[0]['name']=='WeyAi'
t=tenants[0]['id'];nodes=lambda:call('nodeList',tenantId=t)['nodes']
if mode=='register':
 assert not nodes();inv=call('nodeInvite',tenantId=t,name='DE-Node-02');print(json.dumps({k:inv[k] for k in ('tenantId','nodeId','token')}))
else:
 for delay in range(45):
  rows=nodes()
  if len(rows)==1 and rows[0]['status']=='online' and rows[0]['seq']>=2:break
  time.sleep(2)
 else:raise RuntimeError('no signed heartbeat')
 print(json.dumps({k:rows[0][k] for k in ('nodeId','seq','status')}))
