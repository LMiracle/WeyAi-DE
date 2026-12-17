import secrets, subprocess
from pathlib import Path
base=Path(__file__).resolve().parents[3]
run=subprocess.check_output
label='de16qa='+secrets.token_hex(8)
volumes=[]
image='weyai-de-lab-r1-release-server:local'
def job(mounts,*args):
    cmd=['docker','run','--rm','--network','none','--entrypoint','python3','-v',str(base/'deploy/enterprise16')+':/app:ro','-v',str(base/'de-server/tenant')+':/lib16:ro']
    for mount in mounts:cmd.extend(['-v',mount])
    return run(cmd+[image,'-B',*args],text=True).strip()
try:
    for i in range(3):volumes.append(run(['docker','volume','create','--label',label],text=True).strip())
    a,b,c=volumes
    setup="import sys;sys.path.insert(0,'/lib16');from fleet16 import Fleet;f=Fleet('/data/db',['slot1','slot2']);"
    keys=job([a+':/data'],'-c',setup+"print([f.reserve(t,t,dict(name='Chen',role='sales')) for t in ('A','B')])")
    job([a+':/data:ro',b+':/backup'],'/app/snapshot16.py','pack','/data','/backup/db.tar','server','v1.6')
    job([c+':/data',b+':/backup:ro'],'/app/snapshot16.py','restore','/backup/db.tar','/data','server','v1.6')
    actual=job([c+':/data'],'-c',setup+"print([f.list(t)[0]['id'] for t in ('A','B')])")
    assert keys==actual and keys
    print('RESTORED two distinct tenants:',actual)
finally:
    for v in volumes:
        if run(['docker','volume','inspect','-f','{{index .Labels "de16qa"}}',v],text=True).strip()==label.split('=')[1]:run(['docker','volume','rm',v])
    print('remaining',run(['docker','volume','ls','-q','--filter','label='+label],text=True).strip() or 'none')
