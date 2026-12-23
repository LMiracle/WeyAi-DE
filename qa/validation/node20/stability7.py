"""Isolated RC7 outage gate; call only inside rc7_dynamic's owned project."""
import json,math,secrets,time,os
from pathlib import Path


def exercise(api,op,employees,compose,docker,tag,node,pins,relogin,output,seconds):
    assert tag.startswith('derc47') and len(employees)==2 and 60<=seconds<=3600
    def service(role):
        cid=compose('--profile','managed','ps','-q',role)
        assert cid and docker('inspect','-f','{{index .Config.Labels "com.docker.compose.project"}}',cid)==tag
        return cid
    control,edge,agent=[service(x) for x in ('server','edge','node')]
    rooms=api('conversations');people={};messages={};samples=[]
    for e in employees:
        room,=[r['id'] for r in rooms if r['kind']=='direct' and e in r['members']]
        cid,=docker('ps','-q','--filter','label=de.node='+node,'--filter','label=de.employee='+e).splitlines()
        people[e]=dict(cid=cid,path='conversations/'+room+'/messages',prefix=secrets.token_hex(8))
    def state(cid):return docker('inspect','-f','{{.State.Status}}',cid)
    def fingerprint(e):
        cid=people[e]['cid'];info=json.loads(docker('inspect',cid))[0]
        assert info['Image']==pins['worker'] and info['Config']['Labels']['de.node']==node
        volume,=[m['Name'] for m in info['Mounts'] if m['Destination']=='/data']
        return [info['Id'],volume,info['State']['StartedAt']]
    initial={e:fingerprint(e) for e in employees}
    crash=os.getenv('DE_RC7_CRASH')=='1'
    start=time.monotonic();target=Path(output)
    def emit(event,**data):
        with target.open('a',encoding='utf8') as out:print(json.dumps(dict(event=event,elapsed=round(time.monotonic()-start,3),**data)),file=out)
    def send(phase):
        for e,p in people.items():
            if phase=='interrupt0' and e!=employees[0]:phase='peer0'
            label=p['prefix']+'-'+phase;body=dict(clientId=label,body='NODE-PROBE '+label)
            sent=time.monotonic();mid=api(p['path'],body)['id'];assert mid not in messages
            messages[mid]=dict(e=e,label=label,sent=sent,phase=phase)
            emit('sent',mid=mid,employee=e,phase=phase)
    def verify(final=False):
        for e,p in people.items():
            rows=api(p['path']);assert len(rows)<95
            for mid,m in messages.items():
                if m['e']!=e:continue
                assert sum(r['id']==mid for r in rows)==1,mid
                found=[r for r in rows if r.get('quotedMessageId')==mid and r['authorId']==e]
                assert len(found)<=1,('duplicate',mid)
                if not found:
                    assert not final and 'reply' not in m,('missing',mid)
                    continue
                r=found[0]
                if m['phase']=='interrupt0':assert '处理期间服务中断' in r['body'],mid
                else:assert r['body']=='NODE-VERIFIED '+m['label'],('wrong response',mid)
                if 'reply' not in m:
                    m.update(reply=r['id'],ms=round(1000*(time.monotonic()-m['sent'])))
                    emit('reply',mid=mid,reply=m['reply'],ms=m['ms'])
                else:assert m['reply']==r['id']
        return all('reply' in m for m in messages.values())
    def wait(fn,label,limit=90):
        end=time.monotonic()+limit
        while time.monotonic()<end:
            if fn():return
            time.sleep(.5)
        raise TimeoutError(label)
    def turn(phase):
        send(phase);wait(verify,phase);print('PASS replies',phase,len(messages),flush=True)
    def sample(phase):
        for e,p in people.items():
            entry=json.loads(docker('exec',p['cid'],'python3','-IB','-c',"""import pathlib,json,time
r=pathlib.Path('/sys/fs/cgroup');files=pathlib.Path('/data').rglob('*')
print(json.dumps(dict(cpu_us=int((r/'cpu.stat').read_text().split()[1]),memory=int((r/'memory.current').read_text()),data=sum(f.stat().st_size for f in files if f.is_file() and not f.is_symlink()),time=time.monotonic())))"""))
            entry.update(employee=e,phase=phase);samples.append(entry);emit('resource',**entry)
    def seq():return next(x['seq'] for x in op('nodeList')['nodes'] if x['nodeId']==node and x['status']=='online')
    emit('begin',project=tag,node=node,initial=initial);turn('warm');sample('warm')
    docker('stop','-t','15',control);assert state(control)=='exited'
    turn('offline');assert state(control)=='exited'
    docker('start',control);wait(lambda:docker('inspect','-f','{{.State.Health.Status}}',control)=='healthy','control health')
    relogin();print('PASS control offline delivery and relogin')
    docker('stop','-t','10',edge);assert state(edge)=='exited'
    send('backlog');time.sleep(3);assert not verify() and all('reply' not in m for m in messages.values() if m['phase']=='backlog')
    assert state(edge)=='exited';docker('start',edge);wait(verify,'backlog drain')
    print('PASS edge disconnected queued and drained');sample('reconnected')
    before=seq();docker('restart','-t','10',agent);wait(lambda:seq()>before,'signed heartbeat')
    assert initial=={e:fingerprint(e) for e in employees}
    print('PASS node restart, seq',before,seq(),'same workers and volumes')
    victim=people[employees[0]]['cid'];docker('restart','-t','15',victim)
    wait(lambda:docker('inspect','-f','{{.State.Health.Status}}',victim)=='healthy','worker restart')
    now=fingerprint(employees[0]);old=initial[employees[0]]
    assert now[:2]==old[:2] and now[2]!=old[2] and fingerprint(employees[1])==initial[employees[1]]
    turn('restart')
    if crash:
        import subprocess
        model=service('model')
        def attempts():return docker('exec',model,'python3','-IB','-c',"from pathlib import Path;p=Path('/tmp/inflight-count');print(p.read_text() if p.exists() else '')")
        assert attempts()==''
        send('interrupt0');wait(lambda:attempts()=='1','inflight marker',25)
        info=json.loads(docker('inspect',victim))[0]
        assert info['Id']==old[0] and info['Config']['Labels']['de.node']==node and info['Config']['Labels']['de.employee']==employees[0]
        assert info['HostConfig']['RestartPolicy']['Name']=='unless-stopped' and info['HostConfig']['Init'] and info['HostConfig']['PidMode']!='host'
        assert len([m for m in messages.values() if m['phase']=='interrupt0'])==1
        emit('model-entered',container=victim,restarts=info['RestartCount'])
        result=subprocess.run(['docker','exec',info['Id'],'python3','-IB','-c',"""import os,signal,pathlib
kids=pathlib.Path('/proc/1/task/1/children').read_text().split()
pids=[int(pid) for pid in kids if int(pid)!=os.getpid() and b'worker16.py' in pathlib.Path('/proc',pid,'cmdline').read_bytes()]
assert len(pids)==1 and pids[0]>1
os.kill(pids[0],signal.SIGKILL)"""],capture_output=True,timeout=12)
        assert b'Traceback' not in result.stderr
        def restarts():return int(docker('inspect','-f','{{.RestartCount}}',victim))
        wait(lambda:restarts()==info['RestartCount']+1,'automatic restart',45)
        wait(lambda:docker('inspect','-f','{{.State.Health.Status}}',victim)=='healthy','healthy after crash')
        assert fingerprint(employees[0])[:2]==old[:2] and fingerprint(employees[1])==initial[employees[1]]
        wait(verify,'interrupted task notice');assert attempts()=='1'
        print('PASS automatic restart, one interruption notice, other employee replied normally')
        emit('restarted',container=victim,restarts=restarts())
    sample('restart');steady=time.monotonic();i=0
    while time.monotonic()-steady<seconds and i<38:
        turn('run'+str(i));sample('run'+str(i));i+=1
        time.sleep(min(max(5,seconds/32),max(0,seconds-(time.monotonic()-steady))))
    assert time.monotonic()-steady>=seconds
    verify(True);assert len({m['reply'] for m in messages.values()})==len(messages)
    for e,p in people.items():
        received=json.loads(docker('exec',p['cid'],'python3','-IB','-c',"import sqlite3,json;db=sqlite3.connect('file:/data/employee/requests.sqlite?mode=ro',uri=True);print(json.dumps([x[0] for x in db.execute('SELECT mid FROM direct_inbox')]))"))
        assert all(received.count(mid)==1 for mid,m in messages.items() if m['e']==e)
        rows=[r for r in samples if r['employee']==e and (r['phase']=='restart' or r['phase'].startswith('run'))]
        cpu=[round((b['cpu_us']-a['cpu_us'])/10000/(b['time']-a['time']),2) for a,b in zip(rows,rows[1:])]
        print('PASS ledger and steady resources',e,'peak sampled bytes',max(x['memory'] for x in rows),'peak interval CPU percent',max(cpu),'data delta',rows[-1]['data']-rows[0]['data'])
    if crash:assert attempts()=='1' and restarts()==info['RestartCount']+1
    normal=sorted(m['ms'] for m in messages.values() if m['phase'].startswith('run'))
    result=dict(messages=len(messages),replies=len(messages),interrupted=int(crash),steadySeconds=round(time.monotonic()-steady),rounds=i,p95ms=normal[math.ceil(.95*len(normal))-1],backlogMs=[m['ms'] for m in messages.values() if m['phase']=='backlog'])
    emit('pass',**result);print('PASS RC7 outage gate',result)
