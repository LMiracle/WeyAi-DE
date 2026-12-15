"""Run the isolated dpkg scenario, or verify an existing receipt without using WSL."""
import argparse, hashlib, importlib.util, json, secrets, sys, time
from pathlib import Path
H=Path(__file__).resolve().parent;Q=H.parent;R=Q.parents[1];E=R/'qa/evidence'
NAME='weyai-de-im-link';DEB=NAME+'_0.1.0~pilot1-1_amd64.deb';ART='de-client/dist/pilot1/'+DEB
PIN='1e9ef4d181ce159f49b64537f4bf216eca0008fb75a11e8b0e7ee8bf3e45e6ca'
PASS='PASS_INSTALLED_IM_LINK_PACKAGE'

def load(n,p):
    s=importlib.util.spec_from_file_location(n,p);m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m
base=load('activation',Q/'im-link-systemd/run.py'); c=base.c

def need(x,why):
    if not x:raise ValueError(why)

def host():
    h=base.host();code="import json,subprocess as s;from pathlib import Path as P;print(json.dumps([s.run(['dpkg-query','-s','weyai-de-im-link'],capture_output=True).returncode]+[P(p).exists() for p in ('/opt/weyai-de/service/im_link.py','/usr/lib/systemd/system/weyai-de-im-link.socket','/usr/lib/systemd/system/weyai-de-im-link.service','/etc/systemd/system/sockets.target.wants/weyai-de-im-link.socket')]))";p=c.wsl([*c.CLEAN,'/usr/bin/python3','-IB','-c',code],20);p.check_returncode();return h,json.loads(p.stdout)

def check_rows(rows,inputs):
    need([x['stage'] for x in rows]==['installed','package_installed','explicit_enable','package_online','reinstalled'],'STAGES');src,p,e,live,end=[x['data'] for x in rows];program='opt/weyai-de/service/im_link.py';units='usr/lib/systemd/system/'+NAME
    paths={program:'de-client/transport/im-link/im_link.py',**{units+s:'de-client/transport/im-link/'+NAME+s for s in ['.service','.socket']},'usr/share/doc/'+NAME+'/README.md':'de-client/transport/im-link/packaging/ADMIN.md'};expect={k:inputs[v]['sha256'] for k,v in paths.items()};need(p['sha256']==end['archive_sha256']==inputs[ART]['sha256']==PIN and p['installed']==live['runtime']==expect and p['owner']==dict.fromkeys(paths,NAME),'PAYLOAD');need(p['db']=='install ok installed|0.1.0~pilot1-1|amd64' and p['seat_unchanged'] and p['socket']=={'ActiveState':'inactive','UnitFileState':'disabled'} and p['service']=={'MainPID':'0','UnitFileState':'static','ActiveState':'inactive'} and p['listener_inode']==p['origin_requests']==0,'DEFAULT_STATE');need(e['socket']['UnitFileState']=='enabled' and e['socket']['SubState']=='listening' and e['link_pid']==0 and e['listener_inode']==live['fd3_inode']>0 and live['script']=='/'+program,'ACTIVATION');need(live['manager_actions']==[['start','qa.target'],['daemon-reload'],['daemon-reload'],['start',NAME+'.socket'],['start','weyai-de-worker.service']],'UNEXPECTED_START');a=live['ready'];b=live['placement'];need(live['worker_uid']>0 and live['scopes']==1 and live['heartbeats']>0 and live['link_pid']>1 and a['release']==src['release'] and a['im_online'] and p['device']==e['device']==a['computer']==b['computer']==end['device'] and b['employee']==a['target']['employee']=='A-sales' and b['org']==a['target']['tenant']=='A' and b['status']=='online' and b['active'] and b['version']=='weyai-de-resident/1','IDENTITY');need(end['state_preserved'] and end['enabled_preserved'] and end['remained_stopped'],'REINSTALL')

def inventory():
    prev=json.loads((E/'verify13-activation-96b61b3e184608a4/receipt.json').read_bytes())['inputs'];items=set(prev)|{ART,'de-client/transport/im-link/packaging/build_deb.py','de-client/transport/im-link/packaging/ADMIN.md'}|{(H/n).relative_to(R).as_posix() for n in ('run.py','test_deb.py','scenario.py')};i=c.inventory(sorted(items));need(all(i[p]['sha256']==v['sha256'] for p,v in prev.items()),'PREVIOUS_INPUT_CHANGED');return i

def readback(d):
    raw=(d/'events.jsonl').read_bytes();r=json.loads((d/'receipt.json').read_bytes());rows=list(map(json.loads,raw.splitlines()));need(r['exit']==0 and r['status']==PASS and r['host_unchanged'] and r['scope_collected'] and r['inputs_unchanged'] and hashlib.sha256(raw).hexdigest()==r['events_sha256'],'RECEIPT');check_rows(rows,r['inputs']);current=inventory();need(current==r['inputs'],'INPUT_DRIFT');return {'status':PASS,'inputs':len(current),'package':DEB,'sha256':PIN,'device':rows[-1]['data']['device']}

def run():
    need(__debug__ and sys.platform=='win32','WINDOWS_LAUNCHER_REQUIRED');inputs=inventory();need(inputs[ART]['sha256']==PIN,'ARCHIVE_HASH');before=host();need(before[1]==[1,False,False,False,False],'HOST_HAS_ADDON');nonce=secrets.token_hex(8);scope='weyai-qa-'+nonce;d=E/('verify13-imlinkpkg-'+nonce);d.mkdir();rows=[];r=dict(status='FAIL',scope=scope,inputs=inputs,exit=None);print(d.relative_to(R),flush=True)
    args=['/usr/bin/systemd-run','--scope','--quiet','--collect','--unit='+scope,'--property=Delegate=yes','--property=TasksMax=384','--property=MemoryMax=3G',*c.CLEAN,'/usr/bin/timeout','-k','5','260','/usr/bin/unshare','--mount','--propagation','private','--uts','--net','--pid','--fork','--kill-child','--mount-proc','/usr/bin/python3','-IB','qa/validation/im-link-package/scenario.py',scope,PIN,*before[0][0]['ns']]
    try:
        p=c.wsl(args,290);r['exit']=p.returncode;r['command']=args
        for line in p.stdout.splitlines():
            if line.startswith(b'{'):rows.append(json.loads(line))
        print('stages:',[x['stage'] for x in rows]);print('failure:',[x['data'] for x in rows if x['stage']=='failure']);r['bootstrap']=[s[:200] for s in p.stderr.decode(errors='replace').splitlines() if s.startswith(('unshare:','timeout:','nsenter:','systemd-run:'))]
    finally:
        deadline=time.monotonic()+10
        while True:
            p=c.wsl(['/usr/bin/systemctl','show','--value','-p','LoadState',scope+'.scope'],12);r['scope_collected']=p.stdout.strip()==b'not-found'
            if r['scope_collected'] or time.monotonic()>deadline:break
            time.sleep(.25)
        r['host_unchanged']=before==host();r['inputs_unchanged']=inputs==inventory();raw=b''.join((json.dumps(x,sort_keys=True)+'\n').encode() for x in rows);(d/'events.jsonl').write_bytes(raw);r['events_sha256']=hashlib.sha256(raw).hexdigest()
        if r['exit']==0 and r['scope_collected'] and r['host_unchanged'] and r['inputs_unchanged']:
            try:check_rows(rows,inputs);r['status']=PASS
            except (KeyError,ValueError) as ex:r['observation_error']=str(ex)
        (d/'receipt.json').write_text(json.dumps(r,indent=2)+'\n',encoding='utf8');print(r['status'],'exit',r['exit'],'collected',r['scope_collected'],'host unchanged',r['host_unchanged'],r.get('observation_error',''))
    need(r['status']==PASS,'SCENARIO_NOT_PASSED');return readback(d)

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--verify',type=Path);a=ap.parse_args();print(json.dumps(readback(a.verify) if a.verify else run()))
