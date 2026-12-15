"""Pre-provisioned ForceCommand entry for one non-root deployment account, one seat."""
import json, os, re, socket, sys
from pathlib import Path

TRUST=Path('/opt/weyai-de/trusted'); SEAT=Path('/var/lib/weyai-de/seat')
PATTERN=r'de-release (probe|upload-runtime|upload-employee|apply|inspect|presence) ([0-9a-f]{64})'

def parse_request(text):
    match=re.fullmatch(PATTERN,text)
    if not match:raise ValueError('ACTION')
    return match.groups()

def main():
    os.umask(0o077)
    verb,digest=parse_request(os.environ.get('SSH_ORIGINAL_COMMAND',''))
    if os.geteuid()==0:raise ValueError('RECEIVER_UID')
    # Isolated Python startup; depend only on root-provisioned code, never the writable seat.
    sys.path.insert(0,str(TRUST));import receiver
    receiver.S,receiver.TRUST=SEAT,TRUST
    if verb=='presence':
        receiver.check(receiver.digest(SEAT/'current/release.json')==digest,'BINDING')
        try:
            with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as s:
                s.settimeout(4);s.connect('/run/weyai-de/employee.sock')
                with s.makefile('rb') as f:line=f.readline(2049)
                if len(line)<=2048 and line.endswith(b'\n'):
                    info=json.loads(line);target=receiver.jsonfile(TRUST/'registration.json')
                    if (type(info) is dict and set(info)=={'release','target','computer','worker','im_online'} and info['release']==digest and info['target']==target and info['im_online'] is True and isinstance(info['computer'],str) and re.fullmatch('[A-Za-z0-9_-]{1,128}',info['computer']) and isinstance(info['worker'],str) and re.fullmatch('[0-9a-f]{32}',info['worker'])):return info
        except (OSError,ValueError):pass
        return {'release':digest,'im_online':None}
    if verb=='probe':
        target=receiver.jsonfile(TRUST/'registration.json')
        receiver.check(target['host']==socket.gethostname(),'TARGET')
        return dict(target=target, runtime_root=receiver.digest(TRUST/'runtime.der'),
                    employee_root=receiver.digest(TRUST/'employee.der'), empty=not any(SEAT.iterdir()))
    return receiver.op(verb,digest)

if __name__=='__main__':
    try: print(json.dumps(main(),sort_keys=True))
    except Exception as exc:
        tag=str(exc) if type(exc) is ValueError and re.fullmatch('[A-Z_]{1,48}',str(exc)) else 'RECEIVER_ERROR'
        print(json.dumps({'error':tag}));sys.exit(2)
