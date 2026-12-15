"""Verify the actual Windows CMD + no-argument branch, not another business run."""
from pathlib import Path
import json,os,re,subprocess as sp,sys,unittest
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
sys.path.insert(0,str(ROOT/'qa/verification'))
import ledger


def browser(url):
    # Return success to webbrowser even on observer failure: never launch the user's browser as fallback.
    folder=Path(os.environ['SALES_CHECK_DIR'])
    result='NOT_PAINTED'
    try:
        if re.fullmatch(r'http://127\.0\.0\.1:[1-9]\d{0,4}/#[a-zA-Z0-9_-]{43}',url):
            probe=sp.run(['node',str(HERE/'draft.mjs')],input=url.encode(),capture_output=True,timeout=52)
            if probe.returncode==0 and probe.stdout==b'DRAFT_ONLY':result='DRAFT_ONLY'
    except Exception:
        result='DRIVER_ERROR'
    ledger.dump(folder/'draft.json',dict(status=result))


class Handoff(unittest.TestCase):
    def test_cmd_opens_draft_enter_stops_without_send(self):
        key='sales.interactive-launch.v1'
        fp,_=ledger.fingerprint(ledger.load(ledger.HERE/'gates.json')[key])
        folder=ledger.RUNS/key/fp
        self.assertTrue((folder/'start.json').exists() and not (folder/'result.json').exists())
        env=dict(os.environ,SALES_CHECK_DIR=str(folder),BROWSER=f'"{Path(sys.executable).as_posix()}" -IB -X utf8 qa/validation/sales-v01/test_handoff.py --observe %s')
        # A pre-fed newline is consumed by wsl.exe while it checks the seat UID.
        # Press Enter only after Chrome has reported the actual rendered draft.
        import time
        with sp.Popen([os.environ['COMSPEC'],'/d','/c',r'de-server\start-sales.cmd'],cwd=ROOT,env=env,
                      stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.PIPE) as proc:
            until=time.monotonic()+294
            while proc.poll() is None and not (folder/'draft.json').is_file() and time.monotonic()<until:
                time.sleep(.15)
            stdout,stderr=proc.communicate(input=b'\r\n',timeout=75)
            p=sp.CompletedProcess(proc.args,proc.returncode,stdout,stderr)
        marker=re.search(rb'sales evidence: (qa/validation/sales-v01/evidence/[a-f0-9]{16})',p.stdout)
        if not marker:
            ledger.dump(folder/'startup.json',dict(exit=p.returncode,stage='no_scene',stderr_bytes=len(p.stderr),python_lookup=b'py.exe' in p.stderr or b"'py'" in p.stderr))
        self.assertIsNotNone(marker)
        file=ROOT/marker[1].decode()/'receipt.json'
        data=ledger.load(file)
        ledger.dump(folder/'scene.json',dict(path=file.relative_to(ROOT).as_posix(),sha256=ledger.digest(file),exit=p.returncode,cleanup=data['cleanup'],stage=data.get('error')))
        self.assertEqual(p.returncode,0)
        self.assertEqual(ledger.load(folder/'draft.json'),{'status':'DRAFT_ONLY'})
        self.assertEqual(data['mode'],'interactive')
        self.assertTrue(data['exit']==data['private_exit']==0 and data['closed'])
        self.assertTrue(all(data['cleanup'][key] for key in ('slot','scope','windows','local_model')))
        self.assertTrue(all(data[key]['closed'] for key in ('member_entry','peer_entry')))
        self.assertFalse(list(folder.glob('headless-*')))
        self.assertIsNone(data['pin'])
        self.assertEqual(data['windows']['calls'],[])
        self.assertFalse(any(data['windows']['control'].values()))
        self.assertEqual(data['local_model']['accepted'],0)
        self.assertEqual(data['private']['model']['origins'],[])
        self.assertNotIn('worker',data['private'])

if __name__=='__main__':
    if sys.argv[1:2]==['--observe']:browser(sys.argv[2])
    else:unittest.main()
