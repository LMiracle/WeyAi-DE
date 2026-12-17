"""Offline DSH release gates. No real credentials, model calls or shared projects."""
import json, os, secrets, subprocess, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[3]
DEPLOY = ROOT/'deploy/enterprise16'
sys.path.insert(0, str(DEPLOY))
import snapshot16, trial, switch16


class Release(unittest.TestCase):
    def test_bundle_fixture(self):
        # Unit fixture only: exercise the actual staging/ZIP code, never load an image.
        import hashlib, runpy, zipfile, offline16
        from unittest.mock import patch
        lock='de-client/runtime16/runtime.lock.json'
        def image(ref):
            if ':offline-' in ref:return tags.get(ref)
            return 'sha256:'+hashlib.sha256(ref.encode()).hexdigest()
        def cli(args,**kwargs):
            op=args[1]
            if op=='context':return 'desktop-linux'
            if op=='run':return (ROOT/lock).read_text()
            if op=='image' and args[2]=='inspect':return json.dumps(['/usr/bin/python3','-B','de-client/enterprise16/worker16.py'])
            if op=='tag':tags[args[3]]=args[2]
            elif op=='image' and args[2]=='rm':del tags[args[3]]
            elif op=='save':Path(args[3]).write_bytes(b'fixture only')
            else:raise AssertionError(op)
            return ''
        import shutil
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);tags={}
            for file in [*DEPLOY.glob('*.py'),*DEPLOY.glob('*.yaml'),DEPLOY/'OFFLINE.md',ROOT/'Start-v1.6.cmd',ROOT/lock,ROOT/'de-server/sales/sales_model.py']:
                path=base/file.relative_to(ROOT);path.parent.mkdir(exist_ok=True,parents=True);shutil.copyfile(file,path)
            (base/'.env').write_bytes(b'NO_EXPORT_CANARY')
            (base/'deploy/enterprise16/private.json').write_bytes(b'NO_EXPORT_CANARY')
            for dsh in (False, True):
                hashes=[]
                for _ in range(2):
                    with patch.object(offline16,'root',base),patch.object(offline16,'image',image),patch.object(subprocess,'check_output',cli),patch.object(sys,'argv',['bundle16.py']+(['--dsh'] if dsh else [])):
                        archive=runpy.run_path(str(DEPLOY/'bundle16.py'))['archive']
                    self.assertEqual(tags,{})
                    hashes.append(offline16.digest(archive))
                    with zipfile.ZipFile(archive) as z:
                        meta=json.loads(z.read('manifest.json'))
                        self.assertEqual(meta['flavor'],'dsh' if dsh else 'standard')
                        self.assertEqual(set(z.namelist()),set(meta['files'])|{'manifest.json'})
                        self.assertEqual(lock in meta['files'],dsh)
                        for name,digest in meta['files'].items():
                            data=z.read(name);self.assertNotIn(b'NO_EXPORT_CANARY',data)
                            self.assertEqual(hashlib.sha256(data).hexdigest(),digest)
                            if name.endswith(('/compose.yaml','/dsh16.yaml')):
                                self.assertNotIn(b':dev',data);self.assertNotIn(b':dsh',data)
                self.assertEqual(*hashes)

    @unittest.skipUnless(os.environ.get('DE_RELEASE_DSH_QA')=='1','disposable Docker volume test')
    def test_docker_volume(self):
        def docker(*args):
            return subprocess.check_output(['docker',*args],cwd=ROOT,env=env,text=True,timeout=160).strip()
        env=dict(os.environ,DE_INTERNAL_TOKEN=secrets.token_hex(32),DE_BOOTSTRAP_TOKEN=secrets.token_hex(32))
        self.assertEqual(docker('context','show'),'desktop-linux')
        project='releasedshqa'+secrets.token_hex(8)
        label='label=com.docker.compose.project='+project
        cmd=['compose','-p',project,*trial.config_args(True)]
        def clean():
            for ls in (['ps','-aq'],['network','ls','-q'],['volume','ls','-q']):
                self.assertFalse(docker(*ls,'--filter',label))
        clean()
        try:
            for role in ('worker1','worker2'):
                cmd_run=[*cmd,'run','--rm','--no-deps','--pull','never','-T','--entrypoint','/usr/bin/python3',role,'-IB','-c']
                script="from pathlib import Path; import os; assert os.path.ismount('/data'); p=Path('/data/employee/dsh-state/session'); "
                docker(*cmd_run,script+"p.parent.mkdir(parents=True);p.write_text('"+role+"')")
                self.assertEqual(docker(*cmd_run,script+'print(p.read_text())'),role)
                self.assertEqual(docker('volume','inspect','-f','{{index .Labels "com.docker.compose.volume"}}',project+'_'+role),role)
        finally:
            docker(*cmd,'down','-v');clean()

    def test_overlay(self):
        env = dict(os.environ, DE_INTERNAL_TOKEN='fixture', DE_BOOTSTRAP_TOKEN='fixture')
        for enabled in (False, True):
            args = trial.config_args(enabled)
            cfg = json.loads(subprocess.check_output(['docker','compose','-p','dshreleaseqa',*args,'config','--format','json'],cwd=ROOT,env=env))['services']
            self.assertEqual(cfg['server']['environment'].get('DE_DSH16'), '1' if enabled else None)
            self.assertEqual(cfg['member']['image'],cfg['server']['image'])
            for key in ('worker1','worker2'):
                self.assertEqual(cfg[key]['image'],'weyai-de16-worker:'+('dsh' if enabled else 'dev'))
                self.assertEqual(cfg[key]['pull_policy'],'never')
                self.assertEqual([(m['source'],m['target']) for m in cfg[key]['volumes']],[(key,'/data')])
                self.assertNotIn('secrets',cfg[key])
                if enabled:self.assertIn('size=256m',cfg[key]['tmpfs'][0])

    def test_switch_config(self):
        from unittest.mock import patch
        with patch.object(switch16.Stack,'inventory',return_value={}),patch.object(switch16.Stack,'run',return_value='desktop-linux') as run:
            stack=switch16.Stack('restoreqa',DEPLOY/'compose.yaml',{},dsh=True)
            stack.compose('start')
            self.assertEqual(run.call_args.args[-3:],('-f',str(DEPLOY/'dsh16.yaml'),'start'))

    def test_cold_roundtrip(self):
        with tempfile.TemporaryDirectory() as root:
            src,dst,bak=[Path(root)/k for k in ('old','new','backup')];bak.mkdir()
            for role in snapshot16.ROLES:
                (src/role).mkdir(parents=True);(dst/role).mkdir(parents=True)
                (src/role/'state').write_text(role)
            rel='employee/dsh-state/session.db'
            for key in ('worker1','worker2'):
                f=src/key/rel;f.parent.mkdir(parents=True);f.write_bytes(secrets.token_bytes(32))
            snapshot16.pack_set(src,bak);snapshot16.restore_set(bak,dst)
            for key in ('worker1','worker2'):
                before=(src/key/rel).read_bytes();self.assertEqual((dst/key/rel).read_bytes(),before)
                (dst/key/rel).write_bytes(b'upgrade');self.assertEqual((src/key/rel).read_bytes(),before)

if __name__=='__main__':unittest.main()
