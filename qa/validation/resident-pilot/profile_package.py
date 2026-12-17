"""Start the actual CMD in a clean extraction, choose isolated Chrome via BROWSER."""
from pathlib import Path
import hashlib,os,json,sys,subprocess as sp,tempfile,zipfile,re,secrets
ROOT=Path(__file__).resolve().parents[3]

def extract(pin,folder):
    path=ROOT/'dist'/('WeyAi-DE-v1.2-pilot-'+pin[:16]+'.zip')
    with path.open('rb') as f:assert hashlib.file_digest(f,'sha256').hexdigest()==pin
    folder.mkdir()
    with zipfile.ZipFile(path) as z:
        names=z.namelist();assert len(names)==len(set(n.casefold() for n in names))
        manifest=json.loads(z.read('manifest.json'))
        assert set(names)==set(manifest['files'])|{'Start-v1.2.cmd','manifest.json'}
        for name in names:
            out=folder/name
            assert out.resolve()==out and out.is_relative_to(folder) and ':' not in name and not name.startswith('.de-local')
            out.parent.mkdir(parents=True,exist_ok=True)
            raw=z.read(name)
            with out.open('xb') as stream:stream.write(raw)
            assert out.read_bytes()==raw
        return len(names)


def test(pin):
    dest=Path(__file__).parent/'evidence'/secrets.token_hex(8);dest.mkdir(parents=True)
    report={'archive':pin}
    with tempfile.TemporaryDirectory(dir=ROOT/'dist') as tmp:
        folder=Path(tmp)/'trial';report['count']=extract(pin,folder)
        import shutil
        env=dict(os.environ,QA_UV=str(shutil.which('uv')),BROWSER='py -3 -IB -X utf8 ../hook.py %s')
        hook=Path(tmp)/'hook.py'
        hook.write_text("import subprocess as sp,sys,json,os\ntry:\n p=sp.run([os.environ['QA_UV'],'run','--offline','--no-project','--with','playwright==1.66.0','--with','openpyxl','python','-IB','-X','utf8',"+repr(str(Path(__file__).with_name('profile_ui.py')))+",'browser'],text=True,input=sys.argv[1]+'\\n',capture_output=True,timeout=290)\n print(json.dumps(json.loads(p.stdout)),flush=True)\nexcept Exception as e:print(json.dumps(dict(stage='hook',error=type(e).__name__)))\nfinally:open('../hookdone','w').close()\n",encoding='utf8')
        wrapper=Path(tmp)/'spawn.py'
        wrapper.write_text("import subprocess,sys\nsubprocess.Popen([sys.executable,'-IB','-X','utf8','../hook.py',sys.argv[1]],stdin=subprocess.DEVNULL)\n",encoding='utf8')
        def launch():
            env['BROWSER']='py -3 -IB -X utf8 ../'+('hook' if env.get('QA_RESUME') else 'spawn')+'.py %s'

            import time
            cp=sp.Popen(['cmd.exe','/d','/c','Start-v1.2.cmd'],cwd=folder,env=env,stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.PIPE)
            if not (Path(tmp)/'stopped').exists():
                for _ in range(350):
                    if (Path(tmp)/'ready').exists() or cp.poll()!=None or (Path(tmp)/'hookdone').exists():break
                    time.sleep(.5)
                if (Path(tmp)/'ready').exists():
                    assert cp.stdin is not None
                    cp.stdin.write(b'2\r\n');cp.stdin.flush();time.sleep(2);(Path(tmp)/'stopped').touch()
            if not env.get('QA_RESUME'):
                for _ in range(320):
                    if (Path(tmp)/'hookdone').exists() or cp.poll()!=None:break
                    time.sleep(.5)
            stdout,stderr=cp.communicate(b'0\r\n',timeout=510)
            out=stdout.decode('utf8','replace').replace('> {','> \n{')
            if '{' in out:out=out[:out.index('{')]+'\n'+out[out.index('{'):]
            for line in out.splitlines():
                if line.startswith('{'):print('browser',json.loads(line),flush=True)
            assert cp.returncode==0 and 'Resident v1.2 verified.' in out,(cp.returncode,[s[:135] for s in out.splitlines() if 'failed' in s or '未确认' in s])
            print('stdout size',len(out),'stderr size',len(stderr),'hook', '{' in out,flush=True)
            return out
        try:
            out=launch()
            report['first']=json.loads(next(l for l in out.splitlines() if l.startswith('{')))
            assert report['first']['stage']=='saved'
            env['QA_RESUME']='1';out=launch()
            report['browser']=json.loads(next(l for l in out.splitlines() if l.startswith('{')))
            print(report['browser'],flush=True)
            assert report['browser']['stage']=='pass' and '服务已停止' in out
            assert '已离职，不再启动' in launch()
            report['retired']=True
        finally:
            key=folder/'.de-local/resident/instance'
            if key.exists():
                nonce=key.read_text().strip();assert re.fullmatch('[a-f0-9]{16}',nonce)
                report['nonce']=nonce
                sp.run(['wsl.exe','-d','Ubuntu-22.04','-u','root','--exec','/usr/bin/python3','-IB','-c',
                    "from pathlib import Path;import shutil,sys;p=Path('/var/lib/weyai-resident')/sys.argv[1];assert p.resolve()==p and not (p/'im/pg/postmaster.pid').exists();shutil.rmtree(p) if p.exists() else None;assert not p.exists()",nonce],check=True)
            (dest/'result.json').write_text(json.dumps(report),encoding='utf8')
    print('PASS',dest.name)

if __name__=='__main__':test(sys.argv[1])