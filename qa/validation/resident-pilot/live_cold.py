"""Isolated cold IM readback after a real employee CSV reply, local only."""
import json, secrets, subprocess, sys, tempfile, time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
sys.path[:0]=[str(ROOT/p) for p in ('de-server/resident','de-client/resident')]
from installed import Installed
from directory_store import Directory,DEFAULT
from resident_capability import validate


def main():
    nonce=secrets.token_hex(8)
    dest=Path(__file__).parent/'evidence'/nonce
    dest.mkdir(parents=True)
    result: dict={'nonce':nonce,'stage':'init'}
    def guest(code):
        subprocess.run(['wsl.exe','-d','Ubuntu-22.04','-u','root','--exec','/usr/bin/python3','-IB','-c',
            "from pathlib import Path;import shutil,sys,subprocess; p=Path('/var/lib/weyai-resident')/sys.argv[1]; assert p.resolve()==p; "+code,nonce],check=True,timeout=20)
    guest('p.mkdir(mode=0o700)')
    try:
        with tempfile.TemporaryDirectory(dir=dest) as tmp:
            for phase in ('first','recover'):
                result['stage']=phase
                host=Installed(tmp,nonce,boot=phase)
                with host:
                    live=host.rec['private']
                    result[phase]={k:live[k] for k in ('guest_ns','pg_started','init_ticks')}
                    if phase=='first':
                        identity={k:host.setup[k] for k in ('computer','room','other')}
                        directory=Directory(Path(tmp)/'directory.sqlite',host.execute,validate)
                        state=directory('state',{})
                        state=directory('save',dict(revision=state['revision'],profile=DEFAULT))
                        state=directory('onboard',dict(revision=state['revision']))
                        assert state['heartbeat']
                        def api(method,body=None):
                            return host.peer.request(dict(op='native_web',member='A-backup',action='rest',method=method,
                                target='/api/conversations/'+identity['room']+'/messages',body=body),timeout=12)
                        host.turn.workspace.write('盘点.txt',b'412.75')
                        host.turn.workspace.write('复核.txt',b'217.36')
                        msg=api('POST',{'body':'读取盘点.txt','clientId':'cold-'+nonce})
                        assert msg['status']==202
                        mid=msg['body']['id']
                        end=time.monotonic()+50
                        while time.monotonic()<end:
                            body=api('GET')['body']
                            rows=body if isinstance(body,list) else body['messages']
                            if len(rows)==2:break
                            time.sleep(.4)
                        reply,=[r for r in rows if r.get('quotedMessageId')==mid]
                        assert reply['authorId']=='A-sales' and '412.75' in reply['body'] and host.turn.last_tool=='workspace'
                        result.update(origin=mid,reply=reply['id'])
                        expiry=host.expiry
                        host.checkpoint()
                    else:
                        assert all(host.setup[k]==v for k,v in identity.items())
                        # Namespace inode numbers may be recycled after a full shutdown.
                        assert all(result['first'][k]!=result['recover'][k] for k in ('pg_started','init_ticks'))
                        directory=Directory(Path(tmp)/'directory.sqlite',host.execute,validate)
                        host.restore(directory.record())
                        assert host.expiry==expiry and directory('state',{})['heartbeat']
                        assert host.turn.last_tool is None and host.turn.bridge.used()==0
                        msg=api('POST',{'body':'读取复核.txt','clientId':'next-'+nonce})
                        assert msg['status']==202
                        follow=msg['body']['id']
                        end=time.monotonic()+50
                        while time.monotonic()<end:
                            body=api('GET')['body']
                            rows=body if isinstance(body,list) else body['messages']
                            if len(rows)==4:break
                            time.sleep(.4)
                        response,=[r for r in rows if r.get('quotedMessageId')==follow]
                        assert '217.36' in response['body'] and '412.75' not in response['body'] and host.turn.last_tool=='workspace'
                        result['follow']=follow
                        assert directory('retire',{'revision':state['revision']})['status']=='retired'
                assert host.rec['private_exit']==0
                guest("pg=p/'im/pg';assert not (pg/'postmaster.pid').exists();assert b'shut down' in subprocess.check_output(['/usr/lib/postgresql/16/bin/pg_controldata',str(pg)],env={'LC_ALL':'C'})")
                facts=host.rec['private']['native']
                assert facts['member']==facts['sql'] and len(facts['sql'])==(2 if phase=='first' else 4)
                if phase=='first':
                    history=facts['sql']
                    assert host.rec['private']['worker_gone']
                else:
                    assert history==facts['sql'][:2] and host.rec['private']['model']['origins']==[follow]
                    history=facts['sql']
                    result.update(stage='pass',same_device=True,same_room=True,history=history)
    finally:
        result['error']=host.rec.get('private_error') if 'host' in locals() else None
        guest("assert not (p/'im/pg/postmaster.pid').exists();shutil.rmtree(p);assert not p.exists()")
        result['removed']=True
        (dest/'result.json').write_text(json.dumps(result),encoding='utf8')
        print(json.dumps(result))

if __name__=='__main__':main()
