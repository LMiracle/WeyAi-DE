"""Cross-process launcher acceptance, isolated local-only scope."""
import json, secrets, sys, subprocess, tempfile, time, os
from pathlib import Path
from urllib.parse import urlsplit
from http.client import HTTPConnection
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'de-server/resident'))


def child(folder,phase):
    from start import Session
    with Session(folder) as app:
        if phase=='retired':
            assert app.directory.record()['status']=='retired' and app.host is None
            return
        u=urlsplit(app.start_admin())
        def api(action,body=None):
            conn=HTTPConnection(u.netloc,timeout=120)
            try:
                conn.request('GET' if body is None else 'POST','/'+action,json.dumps(body) if body else None,
                             {'Authorization':'Bearer '+u.fragment,'Origin':'http://'+u.netloc,'Content-Type':'application/json'})
                res=conn.getresponse();data=json.loads(res.read())
                assert res.status==200,(action,res.status,data.get('error'))
                return data
            finally:conn.close()
        state=api('state')
        if phase=='first':
            assert state['status']=='draft' and app.host is None
            state=api('save',dict(revision=state['revision'],profile=state['profile']))
            state=api('onboard',{'revision':state['revision']})
        if phase=='recover' and os.getenv('QA_PAUSED'):
            assert state['status']=='paused' and app.host is None
            state=api('resume',{'revision':state['revision']})
        assert state['status']=='running' and state['heartbeat']
        host=app.host
        def member(body=None):
            return host.peer.request(dict(op='native_web',member='A-backup',action='rest',
                method='POST' if body else 'GET',target='/api/conversations/'+host.setup['room']+'/messages',body=body),timeout=15)
        def rows():
            data=member()['body'];return data if isinstance(data,list) else data['messages']
        first=phase=='first'
        assert len(rows())==(0 if first else 2) and host.turn.last_tool is None
        if first:
            host.turn.workspace.write('盘点.txt',b'304.52')
            host.turn.workspace.write('库存.csv',b'code,total\nP,712.38')
        msg=member(dict(body='读取盘点.txt' if first else '读取库存.csv' ,clientId=secrets.token_hex(12)))
        assert msg['status']==202
        mid=msg['body']['id'];end=time.monotonic()+55
        while time.monotonic()<end:
            answers=[r for r in rows() if r.get('quotedMessageId')==mid]
            if answers:break
            time.sleep(.4)
        answer,=answers
        assert answer['authorId']=='A-sales' and ('304.52' if first else '712.38') in answer['body']
        assert host.turn.last_tool=='workspace' and host.turn.bridge.used()==0
        if first and os.getenv('QA_PAUSED'):
            assert api('pause',{'revision':state['revision']})['status']=='paused'
        if not first:
            assert api('retire',{'revision':state['revision']})['status']=='retired'
            assert member({'body':'拒绝'})['status']==410
    facts=host.rec['private'];history=facts['native']
    assert host.rec['private_exit']==0 and facts['worker_gone'] and history['member']==history['sql']
    assert facts['model']['origins']==[mid]
    if not first:assert facts['retired_in_session']['device_revoked']
    (folder/(phase+'.json')).write_text(json.dumps(dict(pid=os.getpid(),nonce=host.nonce,room=host.setup['room'],
        device=state['device'],lease=host.expiry,history=history['sql'])),encoding='utf8')


def main():
    evidence=Path(__file__).parent/'evidence'/secrets.token_hex(8)
    evidence.mkdir(parents=True)
    with tempfile.TemporaryDirectory(dir=evidence) as tmp:
        folder=Path(tmp)/'trial'
        try:
            for phase in ('first','recover','retired'):
                subprocess.run([sys.executable,'-IB','-X','utf8',__file__,str(folder),phase],check=True,timeout=150)
            a,b=[json.loads((folder/(p+'.json')).read_bytes()) for p in ('first','recover')]
            assert a['pid']!=b['pid'] and all(a[k]==b[k] for k in ('room','device','nonce','lease'))
            assert len(b['history'])==4 and a['history']==b['history'][:2]
            assert not (folder/'employee').exists()
            report=dict(first=a,second=b,retired_no_restart=True)
        finally:
            if (folder/'instance').exists():
                nonce=(folder/'instance').read_text().strip()
                import re
                assert re.fullmatch('[a-f0-9]{16}',nonce)
                subprocess.run(['wsl.exe','-d','Ubuntu-22.04','-u','root','--exec','/usr/bin/python3','-IB','-c',
                    "from pathlib import Path;import shutil,sys;p=Path('/var/lib/weyai-resident')/sys.argv[1];assert p.resolve()==p and not (p/'im/pg/postmaster.pid').exists();shutil.rmtree(p) if p.exists() else None;assert not p.exists()",nonce],check=True)
    (evidence/'result.json').write_text(json.dumps(report),encoding='utf8')
    print('PASS',evidence.name,a['nonce'],a['pid'],b['pid'])

if __name__=='__main__':
    if len(sys.argv)==1:main()
    else:child(Path(sys.argv[1]),sys.argv[2])
