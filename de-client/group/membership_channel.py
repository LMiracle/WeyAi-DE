"""Supervised single-seat DE-Client reader. Bootstrap exclusively via private inherited FDs."""
import json,os,re,socket,sys
from pathlib import Path


def serve(link,read_group):
    with link, link.makefile('rb') as stream:
        while True:
            raw=stream.readline(513)
            if not raw:return
            try:
                if len(raw)>512 or not raw.endswith(b'\n'):return
                req=json.loads(raw)
                if not isinstance(req,dict) or set(req)!={'nonce','group'} or not isinstance(req['nonce'],str) or not re.fullmatch('[a-f0-9]{32}',req['nonce']) or not isinstance(req['group'],str) or not re.fullmatch('[A-Za-z0-9][A-Za-z0-9_.-]{0,79}',req['group']):return
            except (ValueError,TypeError):return
            try:v=read_group(req['group'])
            except Exception:v=None
            reply=json.dumps(dict(nonce=req['nonce'],receipt=v),separators=(',',':'),allow_nan=False).encode()+b'\n'
            if len(reply)>2304:return
            try:link.sendall(reply)
            except OSError:return


def main():
    from tenant_membership import need,observe
    from tenant_worker import active_profile
    from employee import Loopback
    need(sys.platform=='linux' and os.geteuid()!=0 and not Path('/mnt').exists() and {n for _,n in socket.if_nameindex()}=={'lo'},'PRIVATE_SEAT_REQUIRED')
    # stdin receives one private boot pipe from the seat supervisor. FD 1 is deliberately
    # a connected full-duplex Unix socket, NOT a log pipe. Both survive bwrap without
    # passing extra file descriptors. No credential is written to the control channel.
    import stat
    need(stat.S_ISFIFO(os.fstat(0).st_mode),'BOOT_PIPE')
    raw=sys.stdin.buffer.read(8193)
    need(0<len(raw)<=8192,'FRAME');boot=json.loads(raw);del raw
    need(isinstance(boot,dict) and set(boot)=={'target','revision','digest','public','computer','im_base','device_token'},'FRAME')
    link=socket.socket(fileno=1);need(link.family==socket.AF_UNIX and link.type==socket.SOCK_STREAM,'GROUP_CHANNEL');link.getpeername()
    if sys.argv[1:]==['--ready']:
        # Verify the active signed slot locally; no assignment lookup or IM call at launch.
        p=active_profile(boot);need(type(p['groups']) is list and p['groups'],'NO_GROUPS');link.sendall(json.dumps(dict(format='de-membership-ready/1',digest=boot['digest'])).encode()+b'\n')
    else:need(not sys.argv[1:],'FORMAT')
    serve(link,lambda group:observe(boot|dict(group=group),active_profile,Loopback))

if __name__=='__main__':
    try:
        sys.path.insert(0,str(Path(__file__).resolve().parent));main()
    except Exception:sys.exit(2)
