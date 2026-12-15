"""Reuse upstream local strace observer; scratch mount is in this task's own directory."""
import sys,runpy,tempfile,subprocess as sp,json,os,secrets,datetime
from pathlib import Path
H=Path(__file__).resolve().parent;R=H.parents[2];S=R/'qa/spikes/weekly-tool-access'
if sys.platform=='win32':
 out=R/'qa/evidence'/('verify13-dm-syscalls-'+datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+secrets.token_hex(2));out.mkdir();argv=['wsl.exe','-d','Ubuntu-22.04','--exec','env','-i','PATH=/usr/sbin:/usr/bin:/bin','LANG=C.UTF-8','timeout','90','python3','-I','-B',Path(__file__).relative_to(R).as_posix()];proc=sp.run(argv,capture_output=True,timeout=110,cwd=R);print('WSL exit:',proc.returncode);assert proc.returncode==0;data=json.loads(proc.stdout);res=runpy.run_path(str(S/'verify.py'))['check'](data);(out/'receipt.json').write_text(json.dumps({'command':argv,'exit':proc.returncode,'result':res,'evidence':data},indent=2,ensure_ascii=False),encoding='utf8');print(out.relative_to(R),res)
elif len(sys.argv)==2:
 local=runpy.run_path(str(S/'os_probe.py'))['local'];local.__globals__['H']=H;local(Path(sys.argv[1]))
else:
 with tempfile.TemporaryDirectory(prefix='strace-',dir=H) as tmp:
  sys.exit(sp.run(['unshare','--mount','--net','--pid','--fork','--kill-child','--mount-proc','--propagation','private',sys.executable,'-I','-B',str(H/'syscalls.py'),tmp]).returncode)
