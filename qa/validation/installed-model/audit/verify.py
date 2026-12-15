"""Read-only, offline audit of the consumed A-02 run. No product or model imports."""
import hashlib,json,re,sys,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[4];E=ROOT/'qa/evidence'
A=E/'verify13-installed-5f560f2f286e2ade';B=E/'verify13-installed-765bdf351ef329df';J=E/'verify13-installed-211004c2b9c85815';V=E/'verify13-bundle-20261208T145408Z-2b6a14'
load=lambda p:json.loads(p.read_bytes());H=lambda b:hashlib.sha256(b).hexdigest()
def filehash(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
assert __debug__
r=load(A/'model-receipt.json');dry=load(B/'model-receipt.json');claim=load(E/'a02-installed-real-model-once/claim.json');layer=load(A/'layer-install.txt');runtime=load(A/'verify.json');neg=load(A/'rejections.json');n=r['nonce']
assert r['mode']=='live' and r['result']=='PASS_INSTALLED_LIVE_DM' and r['external_attempts']==1 and r['model']['http']==200 and r['exit']==0
assert r['preflight']==B.name and dry['result']=='PASS_OFFLINE' and dry['external_attempts']==0 and dry['nonce']!=n and r['inputs']==dry['inputs']
assert all(filehash(ROOT/k)==v for k,v in r['inputs'].items());assert r['markers'][-1]==dry['markers'][-1]=='@clean_exit'
assert layer==load(J/'layer-install.txt')==load(B/'layer-install.txt') and runtime==load(J/'verify.json') and not (A/'issue.txt').exists()
archive=J/'layer/employee.zip';assert layer['employee_sha256']==filehash(archive)=='7b9a9d39a907e8924ddca82deb090b2c297abd2bfa4804e27eb10496572071bf'
assert layer['runtime_sha256']==filehash(V/'artifact/candidate.zip')=='46667ef70cb0380ed8fa4354629bfc822de5bb2773ea21a40959909bfbe9fa3b' and filehash(J/'layer/root.der')==layer['root_sha256']=='c86f3831d1059d12fe1f2ac235b9bc11d442e6a22a46dee690fe97b8d659aa7a'
with zipfile.ZipFile(archive) as z:
    manifest=json.loads(z.read('manifest.json'));assert H(z.read('manifest.json'))==layer['manifest_sha256'] and manifest['runtime_manifest_sha256']==runtime['manifest_sha256'];assert manifest['files']==layer['files']=={k:H(z.read(k)) for k in ('engine.py','employee.py')}
assert neg['wrong_registration']=='BINDING' and neg['wrong_target_entries']==0 and neg['changed_employee_code']=='PAYLOAD' and not neg['employee_active'] and neg['altered_zip']!=layer['employee_sha256']
no,o,observed,req,b,ex,db=r['events'];assert [i['event'] for i in r['events']]==['unassigned-denied','online','observed-input','model-input','business','employee-exit','sql'];assert no['exit']==2 and no['modelRequests']==0 and o['entrySha']==layer['files']['employee.py'] and o['entry'].endswith('/ns-'+n+'/seat/app/employee.py')
assert db['assignment']==[dict(tenant='A',employee='A-sales',host='A-test-linux',computer=o['computer'])] and o['tenant']=='A' and o['employee']=='A-sales' and b['modelRequests']==ex['modelRequests']==1
assert db['rows']==b['hist'] and len(db['rows'])==2 and db['runs']==db['llm']==0 and b['otherHistory']==404
u,v=db['rows'];x,y=map(int,re.fullmatch(r'请汇总两笔合成金额：([0-9]{1,4})元和([0-9]{1,4})元，只返回合计。',u['body']).groups());assert v['body']==f'合计{x+y}元。' and u['body']==req['text'] and H(u['body'].encode())==observed['body_sha256']==b['input']['body_sha256'];assert (x,y)==(10+int(n[:3],16),20+int(n[3:6],16));assert u['id']==observed['origin']==b['posted']['origin']==v['quote'] and v['id']==b['posted']['reply']!=u['id'];assert u['author']=='A-requester' and v['author']=='A-sales' and observed['room']==u['room']==v['room'] and u['quote'] is None
assert H(v['body'].encode())==r['model']['public_sha256']==b['posted']['body_sha256'] and b['requestSha']==req['requestSha'] and b['posted']['engine']['finish']=='completed' and b['posted']['engine']['sdk_exit']==ex['exit']==0
body={'messages':[{'role':'system','content':'输出格式严格为：合计N元。将 N 换为十进制整数，不要空格或解释。'},{'role':'user','content':u['body']}],'stream':False,'max_tokens':256};assert H(json.dumps(body,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode())==claim['body_sha256']==r['model']['projection_sha256'] and claim['nonce']==n
assert not (ROOT/'qa/validation/installed-dm'/('ns-'+n)).exists()
print('PASS_OFFLINE_READBACK',v['body'],'provider=200 dsh=completed im_rows=2 external_attempts=1 mismatch_entries=0 tampered_employee=inactive')
