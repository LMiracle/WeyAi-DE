"""Exercise the exact frozen zip on this provisioned PC, not its source directory."""
from pathlib import Path
import json, os, re, shutil, subprocess as sp, sys, tempfile, time, unittest, zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0,str(ROOT/'qa/verification'))
import ledger


class CleanRoom(unittest.TestCase):
    def test_start_cmd_from_empty_directory(self):
        self.launch('pilot.clean-room.v1', False)

    def test_frozen_employee_lifecycle(self):
        self.launch('pilot.clean-business.v1', True)

    def launch(self,key,business):
        spec = ledger.load(ledger.HERE/'gates.json')[key]
        fp,identity = ledger.fingerprint(spec)
        run = ledger.RUNS/key/fp
        self.assertTrue((run/'start.json').exists() and not (run/'result.json').exists())
        artifact, = [i for i in spec['inputs'] if i.startswith('dist/WeyAi-DE-v1.0-local-')]
        pin = identity['inputs'][artifact]
        self.assertEqual(pin,spec['archive_sha256'])
        if business:
            passed = ledger.load(ROOT/spec['prerequisite'])
            self.assertEqual(passed['status'],'PASS')
            self.assertEqual(ledger.load((ROOT/spec['prerequisite']).with_name('scene.json'))['archive'],pin)
        summary = dict(archive=pin,mode='business' if business else 'interactive',stage='extract')
        root = None
        try:
            with tempfile.TemporaryDirectory(dir=ROOT.parent,prefix='WeyAi-DE-pilot-check-') as tmp:
                root = Path(tmp)
                self.assertFalse(root.resolve().is_relative_to(ROOT))
                self.assertFalse(list(root.iterdir()))
                with zipfile.ZipFile(ROOT/artifact) as archive:
                    doc = json.loads(archive.read('manifest.json'))
                    self.assertEqual(set(archive.namelist()),set(doc['files'])|{'Start.cmd','manifest.json'})
                    self.assertEqual(len(set(archive.namelist())),len(archive.namelist()))
                    for name in archive.namelist():
                        self.assertTrue((root/name).resolve().is_relative_to(root) and chr(92) not in name and ':' not in name)
                    archive.extractall(root)
                summary.update(files=len(doc['files']),manifest=ledger.digest(root/'manifest.json'),pins=doc['pins'])
                env = os.environ.copy()
                cmd = [env['COMSPEC'],'/d','/c','Start.cmd']
                if business:
                    cmd.append('--smoke')
                else:
                    # Use the existing browser observer, with all product assets from the zip.
                    env.update(PILOT_CHECK_DIR=str(run),BROWSER=f'"{Path(sys.executable).as_posix()}" -IB -X utf8 "{(HERE/"test_handoff.py").as_posix()}" --observe %s')
                summary['stage']='start_cmd'
                with sp.Popen(cmd,cwd=root,env=env,stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.PIPE) as proc:
                    if not business:
                        until=time.monotonic()+210
                        while proc.poll() is None and not (run/'draft.json').exists() and time.monotonic()<until:
                            if any(root.glob('qa/validation/pilot-v1/evidence/*/receipt.json')):break
                            time.sleep(.15)
                    stdout,stderr = proc.communicate(input=b'' if business else b'\r\n',timeout=515 if business else 78)
                summary.update(exit=proc.returncode,checked=b'Pilot files verified' in stdout,stderr_bytes=len(stderr))
                marker = re.search(rb'pilot evidence: (qa/validation/pilot-v1/evidence/[a-f0-9]{16})',stdout)
                self.assertIsNotNone(marker)
                file = root/marker[1].decode()/'receipt.json'
                self.assertTrue(file.is_file())
                shutil.copyfile(file,run/'receipt.json')
                data = ledger.load(run/'receipt.json')
                summary.update(receipt=ledger.digest(run/'receipt.json'),stage=data.get('error') or 'audit',
                               cleanup=data['cleanup'],private_exit=data.get('private_exit'),model=data.get('local_model'))
                self.assertTrue(summary['checked'])
                self.assertEqual(proc.returncode,0)
                self.assertTrue(data['exit']==data['private_exit']==0 and data['closed'])
                self.assertTrue(all(data['cleanup'][k] for k in ('slot','scope','windows','local_model')))
                self.assertTrue(all(data[k]['closed'] for k in ('member_entry','peer_entry')))
                self.assertEqual(data['private_result']['im_source'],doc['pins']['cumora'])
                self.assertEqual(data['local_model']['remote_calls'],0)
                if business:
                    self.assertIs(data['pilot_verified'],True)
                    self.assertEqual(data['mode'],'browser-smoke')
                    o,b=data['private'],data['browser']
                    self.assertEqual(o['package']['runtime_sha256'],doc['pins']['runtime'])
                    self.assertEqual({o['maintenance_'+str(i)]['after']['package']['sha256'] for i in range(1,5)},set(doc['pins']['employees'].values()))
                    self.assertEqual((b['stage'],b['pausedHTTP'],b['deniedStatus']),('done',423,410))
                    self.assertEqual(o['retired_in_session']['device_status'],401)
                    self.assertTrue(o['retired_in_session']['workspace_absent'])
                    self.assertEqual(len(b['checks']),6)
                    self.assertEqual(b['historyAfter'],b['chats']['owner'])
                else:
                    self.assertEqual(ledger.load(run/'draft.json'),{'status':'DRAFT_ONLY'})
                    self.assertEqual(data['mode'],'interactive')
                    self.assertIsNone(data['pin'])
                    self.assertFalse(any(data['windows']['control'].values()))
                    self.assertEqual(data['private']['model']['origins'],[])
                    self.assertEqual(data['windows']['calls'],[])
                    self.assertEqual(data['local_model']['accepted'],0)
                    self.assertNotIn('worker',data['private'])
                    self.assertFalse(list(run.glob('headless-*')))
                self.assertTrue(all(ledger.digest(root/k)==v for k,v in doc['files'].items()))
                summary['stage']='done'
        except Exception as exc:
            summary['failure'] = dict(kind=type(exc).__name__, line=exc.__traceback__.tb_lineno)
            raise
        finally:
            summary['tree_removed']=root is not None and not root.exists()
            ledger.dump(run/'scene.json',summary)
        self.assertTrue(summary['tree_removed'])

if __name__=='__main__':
    unittest.main(defaultTest='CleanRoom.test_start_cmd_from_empty_directory')
