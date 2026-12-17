"""Local Windows development trial. No database deletion or automatic image replacement."""
import json,os,secrets,subprocess,sys,webbrowser,urllib.request
from pathlib import Path
root=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(root/'de-server/sales'))
import sales_model


def config_args(dsh):
    args=['-f','deploy/enterprise16/compose.yaml']
    if dsh:args.extend(['-f','deploy/enterprise16/dsh16.yaml'])
    if dsh and os.environ.get('DE_SKILL_PUBLIC_KEY'):
        key=Path(os.environ['DE_SKILL_PUBLIC_KEY'])
        if not key.is_absolute() or not key.is_file() or key.stat().st_size>2048 or not key.read_bytes().startswith(b'-----BEGIN PUBLIC KEY-----'):
            raise SystemExit('DE_SKILL_PUBLIC_KEY 必须是独立的公钥 PEM 绝对路径')
        args.extend(['-f','deploy/enterprise16/skills16.yaml'])
    return args


def main(check,dsh=False,offline=False):
    if subprocess.check_output(['docker','context','show'],text=True).strip()!='desktop-linux':
        raise SystemExit('请切换到本机 Docker Desktop Linux 容器。')
    project=('weyai16offline' if offline else 'weyai16trial')+('dsh' if dsh else '')
    if check:project='trialqa'+secrets.token_hex(6)
    vault=root/'.de16'/project/'private.json'
    env=dict(os.environ,DE_SERVER_PORT='18661',DE_MEMBER_PORT='18662',DE_MODEL_URL='http://host.docker.internal:18663')
    def compose(*args):
        return subprocess.check_output(['docker','compose','-p',project,*config_args(dsh),*args],cwd=root,env=env,text=True).strip()
    if check or not vault.exists():
        if subprocess.check_output(['docker','volume','ls','-q','--filter','label=com.docker.compose.project='+project]).strip():
            raise SystemExit('检测到历史卷但缺少原凭证，请恢复后再试。')
        credentials={k:secrets.token_hex(32) for k in ('DE_BOOTSTRAP_TOKEN','DE_INTERNAL_TOKEN')}
        if not check:
            vault.parent.mkdir(parents=True,exist_ok=True)
            with vault.open('x') as f:json.dump(credentials,f)
    else:credentials=json.loads(vault.read_text())
    env.update(credentials)
    if check:env.update(DE_SERVER_PORT='0',DE_MEMBER_PORT='0')
    with sales_model.local(0 if check else 18663) as engine:
        env['DE_MODEL_URL']='http://host.docker.internal:'+str(engine.port)
        installed={m['name'] for m in engine.request('/api/tags')['models']}
        env['DE_LOCAL_MODELS']=','.join(m for m in (sales_model.MODEL,'qwen3:4b') if m in installed)
        if dsh:
            services=json.loads(compose('config','--format','json'))['services']
            for role,service in services.items():
                cid=compose('ps','-aq',role)
                if not cid:continue
                def inspect(kind,ref,fmt):
                    return subprocess.check_output(['docker',kind,'inspect','-f',fmt,ref],text=True).strip()
                if inspect('container',cid,'{{.Image}}')!=inspect('image',service['image'],'{{.Id}}'):
                    raise SystemExit('已有容器镜像不匹配，请按冷备升级流程处理：'+role)
        try:
            compose('up','-d','--wait','--wait-timeout','110','--no-recreate')
            for service,title in [('server','数字员工管理'),('member','企业会话')]:
                addr=compose('port',service,'8080')
                if not addr.startswith('127.0.0.1:'):raise RuntimeError('LOCAL_ONLY')
                if service=='server':admin=addr
                with urllib.request.urlopen('http://'+addr+'/',timeout=6) as page:
                    assert title in page.read().decode()
            req=urllib.request.Request('http://'+admin+'/api/state',b'{}',{'Authorization':'Bearer '+credentials['DE_BOOTSTRAP_TOKEN'],'Content-Type':'application/json'})
            with urllib.request.urlopen(req,timeout=8) as response:
                assert json.load(response)['actor']['role']=='platform'
            print('管理台 http://'+admin+'/    成员会话 http://'+addr+'/')
            if not check:
                print('平台凭证（请勿转发）：',credentials['DE_BOOTSTRAP_TOKEN'])
                webbrowser.open('http://127.0.0.1:18661/')
                input('保持此窗口运行。按回车停止本轮服务，保留数据。')
        finally:
            if check:
                compose('down','-v')
                for cmd in (['ps','-aq'],['network','ls','-q'],['volume','ls','-q']):
                    assert not subprocess.check_output(['docker',*cmd,'--filter','label=com.docker.compose.project='+project]).strip()
                print('cleanup verified',project)
            else:compose('stop')

if __name__=='__main__':main('--check' in sys.argv,'--dsh' in sys.argv)
