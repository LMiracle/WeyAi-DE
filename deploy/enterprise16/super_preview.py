import os,json,secrets,subprocess as sp,sys,urllib.request as u
from pathlib import Path
root=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(root/'de-server/sales'))
import sales_model
project='weyai17preview'
vault=root/'.de16'/project/'private.json'
if sp.check_output(['docker','context','show'],text=True).strip()!='desktop-linux':raise SystemExit('context')
if not vault.exists():
    if sp.check_output(['docker','volume','ls','-q','--filter','name='+project]).strip():raise SystemExit('restore credentials first')
    vault.parent.mkdir(parents=True,exist_ok=True)
    with vault.open('x') as f:json.dump({k:secrets.token_hex(32) for k in ('DE_INTERNAL_TOKEN','DE_BOOTSTRAP_TOKEN')},f)
credentials=json.loads(vault.read_bytes())
images={'worker':'weyai-de16-worker:resume17','server':'weyai-de16-server:im17','im':'weyai-de16-im:im17'}
ids={k:sp.check_output(['docker','image','inspect','-f','{{.Id}}',v],text=True).strip() for k,v in images.items()}
services: dict[str,dict]={name:dict(image=ids[role]) for name,role in [('worker1','worker'),('worker2','worker'),('server','server'),('member','server'),('im','im')]}
overlay: dict=dict(services=services)
endpoint=os.getenv('DE_WEYTOKEN_URL','')
wrap=vault.with_name('memory-wrap.bin')
if not wrap.exists():
    with wrap.open('xb') as stream:stream.write(secrets.token_bytes(32))
if wrap.stat().st_size!=32:raise SystemExit('Invalid wrapping key')
overlay['secrets']=dict(de_slot_wrap=dict(file=str(wrap)))
for name in ('worker1','worker2','server'):
    services[name].update(environment=dict(DE_WEYTOKEN_URL=endpoint),secrets=['de_slot_wrap'])
import hashlib,hmac
signing=hmac.new(wrap.read_bytes(),b'de-im-member-v1',hashlib.sha256).hexdigest()
for role in ('im','member'):services[role]['environment']={'DE_IM_SIGNING_KEY':signing}
from contextlib import nullcontext
from types import SimpleNamespace
reuse='--reuse-model' in sys.argv
with (nullcontext(SimpleNamespace(request=lambda _:json.load(u.urlopen('http://127.0.0.1:18673/api/tags',timeout=5)))) if reuse else sales_model.local(18673)) as engine:
    models=[m['name'] for m in engine.request('/api/tags')['models']]
    env=dict(os.environ,**credentials,DE_SERVER_PORT='18671',DE_MEMBER_PORT='18672',DE_MODEL_URL='http://host.docker.internal:18673',DE_LOCAL_MODELS=','.join(m for m in (sales_model.MODEL,'qwen3:4b') if m in models))
    def compose(*args):
        return sp.run(['docker','compose','-p',project,'-f','deploy/enterprise16/compose.yaml','-f','deploy/enterprise16/dsh16.yaml','-f','-',*args],cwd=root,env=env,text=True,input=json.dumps(overlay),check=True,stdout=sp.PIPE).stdout.strip()
    compose('up','-d',*(['--no-recreate'] if '--upgrade' not in sys.argv else []),'--pull','never','--wait','--wait-timeout','110')
    for name,spec in services.items():
        assert sp.check_output(['docker','inspect','-f','{{.Image}}',compose('ps','-q',name)],text=True).strip()==spec['image']
    for port,title in [(18671,'tenantPicker'),(18672,'/sso/start')]:
        assert title in u.urlopen(f'http://127.0.0.1:{port}/',timeout=6).read().decode()
    assert 'name="username"' in u.urlopen('http://127.0.0.1:18671/',timeout=6).read().decode()
    if '--init-admin' in sys.argv:
        import tkinter as tk
        window=tk.Tk();window.withdraw()
        password=secrets.token_urlsafe(18)
        sp.run(['docker','exec','-i',compose('ps','-q','server'),'python3','-B','/enterprise/login16.py'],input=password.encode(),check=True)
        def api(op,body,session=''):
            headers={'Content-Type':'application/json'}
            if session:headers['Authorization']='Bearer '+session
            req=u.Request('http://127.0.0.1:18671/api/'+op,json.dumps(body).encode(),headers)
            return json.load(u.urlopen(req,timeout=15))
        session=api('login',dict(username='admin',password=password))['session']
        assert api('state',{},session)['actor']['role']=='platform'
        assert api('logout',{},session)['ok']
        print('LOGIN VERIFIED; SESSION REVOKED',flush=True)
        window.title('WeyAi · 超级管理员首次登录');window.attributes('-topmost',True)
        tk.Label(window,text='账号：admin    请保存初始密码，登录后点击「修改密码」',padx=22,pady=15).pack()
        field=tk.Entry(window,width=35,font=('Consolas',14));field.insert(0,password);field.configure(state='readonly');field.pack()
        tk.Button(window,text='已保存，关闭窗口',command=window.destroy).pack(pady=16)
        window.deiconify();window.update();print('LOCAL WINDOW VISIBLE',window.winfo_viewable(),flush=True)
        window.mainloop()
    print('READY 18671 18672',flush=True)
    if reuse:sys.exit(0)
    input('Enter to stop preview only')
    compose('stop')
