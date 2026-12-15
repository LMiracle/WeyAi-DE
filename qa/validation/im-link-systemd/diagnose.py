"""QA-only entry for diagnosing the first failed activation; never a pass candidate.
Invoke the unedited product main under the same unit restrictions. Report only
stack locations, exception type, errno and public credential file modes.
"""
import json, os, runpy, socket, stat, sys, traceback
from pathlib import Path

def report(code, exc):
    data=dict(tag=code,uid=os.geteuid(),pid=os.getpid(),listen_pid_match=os.getenv('LISTEN_PID')==str(os.getpid()),one_fd=os.getenv('LISTEN_FDS')=='1',credential_dir_present='CREDENTIALS_DIRECTORY' in os.environ)
    path=Path(os.getenv('CREDENTIALS_DIRECTORY','/missing'))
    for name in ('binding','release','ca'):
        try:
            f=path/name; s=f.stat();data[name]=[s.st_uid,stat.S_IMODE(s.st_mode),os.access(f,os.R_OK)]
        except OSError as e:data[name]=[e.errno]
    data['type']=type(exc).__name__;data['errno']=getattr(exc,'errno',None);data['frames']=[(Path(f.filename).name,f.name,f.lineno) for f in traceback.extract_tb(exc.__traceback__)[-8:]]
    if isinstance(exc,ModuleNotFoundError):data['stdlib_missing']=(exc.name if exc.name in sys.stdlib_module_names else 'other')
    if isinstance(exc,ssl_error()):data['tls_reason']=getattr(exc,'reason',None)
    with socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM) as s:s.sendto(json.dumps(data).encode(),'/run/qa-im-link-diagnostic.sock')

def ssl_error():
    try:from ssl import SSLError;return SSLError
    except ImportError:return ()

try:runpy.run_path('/opt/weyai-de/service/im_link.py',run_name='activation_diagnostic')['main']()
except Exception as e:
    report('DIAGNOSTIC_ONLY',e);sys.exit(1)
