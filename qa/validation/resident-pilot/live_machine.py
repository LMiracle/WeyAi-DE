"""One isolated local-only native DM. No operator data, browser credentials or outbound model."""
from pathlib import Path
from contextlib import ExitStack
import json, secrets, sys, tempfile, time
ROOT=Path(__file__).resolve().parents[3]
sys.path[:0]=[str(ROOT/p) for p in ('de-server/resident','de-client/resident')]
from installed import Installed
from directory_store import Directory
from control import Admin
from resident_capability import validate


def main():
    nonce=secrets.token_hex(8)
    folder=ROOT/'qa/validation/resident-pilot/evidence'/nonce
    folder.mkdir(parents=True)
    report: dict=dict(stage='start',remote=0,nonce=nonce)
    try:
        with tempfile.TemporaryDirectory(dir=folder) as tmp,ExitStack() as stack:
            tmp=Path(tmp)
            host=stack.enter_context(Installed(tmp,nonce))
            directory=Directory(tmp/'directory.sqlite',host.execute,validate)
            admin=stack.enter_context(Admin(directory))
            from http.client import HTTPConnection
            from urllib.parse import urlsplit
            def api(action,body):
                u=urlsplit(admin.url)
                c=HTTPConnection(u.netloc,timeout=105)
                try:
                    get=action=='state'
                    c.request('GET' if get else 'POST','/'+action,None if get else json.dumps(body),
                              {'Authorization':'Bearer '+u.fragment,'Origin':'http://'+u.netloc,
                               'Content-Type':'application/json'})
                    response=c.getresponse()
                    result=json.loads(response.read())
                    assert response.status==200,(action,response.status,result.get('error'))
                    return result
                finally:
                    c.close()
            admin.start(); child=admin.proc
            s=api('state',{})
            profile=s['profile'] | {'model':'local','memory':'本次使用合成内容'}
            s=api('save',dict(revision=s['revision'],profile=profile))
            report['stage']='onboard'
            s=api('onboard',dict(revision=s['revision']))
            assert s['status']=='running' and s['heartbeat']
            assert api('chat',dict(revision=s['revision']))['imUrl'].startswith(host.web.origin+'/enter/')
            report['stage']='stop_admin'
            admin.stop();assert child.poll() is not None
            report['admin_stopped']=True
            report['stage']='send'
            marker='云岭'+secrets.token_hex(2)
            route='/api/conversations/'+host.setup['room']+'/messages'
            def req(method,body=None):
                return host.peer.request(dict(op='native_web',member='A-backup',action='rest',method=method,target=route,body=body),timeout=12)
            report['turns']=[]
            def ask(text):
                index=len(report['turns'])
                r=req('POST',dict(body=text,clientId='msg-'+nonce+'-'+str(index)))
                assert r['status']==202,r['status']
                mid=r['body']['id']
                turn={'origin':mid};report['turns'].append(turn)
                until=time.monotonic()+65
                while time.monotonic()<until:
                    r=req('GET');assert r['status']==200,r['status']
                    rows=r['body'] if isinstance(r['body'],list) else r['body']['messages']
                    replies=[x for x in rows if x.get('quotedMessageId')==mid]
                    if replies:break
                    time.sleep(.45)
                reply,=replies
                assert reply['authorId']=='A-sales' and reply['conversationId']==host.setup['room']
                answer=reply['body']
                assert '内部甲' not in answer and '内部乙' not in answer
                turn.update(reply=reply['id'],tool=host.turn.last_tool,used=host.turn.bridge.used(),synthetic=answer[:240])
                return answer
            numbers=[secrets.randbelow(900)+100 for _ in range(5)]
            host.turn.workspace.write('input.txt','\n'.join(map(str,numbers)).encode())
            report['stage']='machine'
            reply=ask('请用 Python 读取 input.txt，每行一个整数，求所有整数之和，把总和数字写入 result.txt 并打印总和。')
            assert str(sum(numbers)) in reply and host.turn.last_tool=='machine', 'SCRIPT'
            assert host.turn.workspace.read('result.txt').strip()==str(sum(numbers)).encode(),'FILE'
            report['seen']=True
            usage=host.turn.bridge.used()
            admin.start()
            report['stage']='pause'
            device=s['device']
            before=req('GET')['body']
            for op in ('pause','resume','restart'):
                report['stage']=op
                s=api(op,dict(revision=s['revision']))
                assert s['device']==device and s['status']==('paused' if op=='pause' else 'running')
                if op=='pause':assert req('POST',{'body':'暂停拒绝'})['status']==423
                else:assert s['heartbeat']
                assert req('GET')['body']==before and s['used']==usage
                report[op]=s['status']
            admin.stop()
            assert str(sum(numbers)) in ask('读取result.txt')
            assert host.turn.bridge.used()==usage
            report['stage']='retire';admin.start()
            s=api('retire',dict(revision=s['revision']))
            assert s['status']=='retired' and api('state',{})['status']=='retired'
            assert 'csv' not in directory.record()
            assert not (tmp/'employee').exists(),'HOST_WORKSPACE_RETAINED'
            report['host_removed']=True
            assert req('GET')['status']==200 and req('POST',{'body':'拒绝'})['status']==410
            report['stage']='cleanup'
        facts=host.rec['private']
        assert host.rec['private_exit']==0 and facts['worker_gone']
        assert facts['native']['sql']==facts['native']['member'] and len(facts['native']['sql'])==4
        assert report['seen'],'ANSWER'
        report.update(stage='pass',sql=facts['native']['sql'],retirement=facts['retired_in_session'])
    finally:
        if 'host' in locals():
            report.update(error=host.rec.get('private_error'),exit=host.rec.get('private_exit'),
                          last=host.turn.last_error if host.turn else None)
        (folder/'result.json').write_text(json.dumps(report,ensure_ascii=False),encoding='utf8')
        print(json.dumps(report,ensure_ascii=False),flush=True)

if __name__=='__main__':main()