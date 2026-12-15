"""Run from WeyAi-DE on Windows with -B. Fresh no-egress run only; no live endpoint option."""
import ctypes,json,os,queue,re,secrets,subprocess,sys,threading,datetime,hashlib
from pathlib import Path
from contextlib import ExitStack
from group_dsh import H,ROOT,runtime,turn,need

def main():
    nonce=secrets.token_hex(8);project='verify13-group-'+nonce;dest=ROOT/'qa/evidence'/project;dest.mkdir();mount=H/('ns-'+nonce);mount.mkdir();p=None
    result={'runId':project,'layer':'pinned upstream integration fixture + uninstalled DE modules + real DSH; no release candidate','model':'local scripted SSE, no remote inference','remoteAttempts':0,'hostSecretsRead':False,'cumora':'v0.18.10 / c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b','events':[],'instances':[],'turns':[],'outcome':'BLOCKED','started':datetime.datetime.now().astimezone().isoformat()};sessions={};stage='start';path=dest/'run.json';srcs=[*H.glob('*.py'),*H.glob('*.ts'),*H.glob('*.mjs'),*H.glob('*.sh'),*(ROOT/'de-client/group').glob('*.mjs')];result['sources']={f.relative_to(ROOT).as_posix():hashlib.sha256(f.read_bytes()).hexdigest() for f in srcs}
    def save():
        temp=dest/'run.part';temp.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf8');temp.replace(path)
    print('run='+project,flush=True);save()
    try:
        system=ctypes.create_unicode_buffer(32768);need(ctypes.windll.kernel32.GetSystemDirectoryW(system,len(system))>0,'SYSTEM_PATH');system=Path(system.value);argv=[str(system/'wsl.exe'),'-d','Ubuntu-22.04','--exec','/usr/bin/env','-i','PATH=/usr/sbin:/usr/bin:/bin','LANG=C.UTF-8','timeout','-k','5','600','unshare','--mount','--propagation','private','--net','--ipc','--pid','--fork','--kill-child','--mount-proc','/bin/bash','--noprofile','--norc','qa/validation/groups/isolated.sh',nonce];p=subprocess.Popen(argv,cwd=ROOT,env={'SystemRoot':str(system.parent),'WINDIR':str(system.parent)},stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL);q=queue.Queue();
        def read():
            for line in p.stdout:q.put(line)
            q.put(None)
        threading.Thread(target=read,daemon=True).start();ready=False;sql=False;expected={'dm','dmAfterCorrection','mention','vocative','humanOnly','statement','split','echo','chatter','sameRole','unclear','barrier','draftRevoke'};cases=set();groups={};stage='offline_cache';
        with ExitStack() as stack:
            while True:
                data=q.get(timeout=200);need(data is not None and len(data)<100000,'IM_EOF');s=data.decode().strip();
                if s.startswith('cache_blobs='):need(re.fullmatch(r'cache_blobs=\d+ npm=246 deb=4',s),'CACHE_CHECK');result['cache']=s;continue
                if s=='TEARDOWN_OK':need(sql,'SQL_MISSING');break
                if not s.startswith('{'):raise RuntimeError(s if re.fullmatch('ERR [a-z]+',s) else 'BAD_FRAME')
                v=json.loads(s);need(not v.get('failure'),v.get('failure','IM_FAILURE'));typ=v['tag'];stage=v.get('case',typ);print(' '+stage,flush=True)
                def launch(unit,who,c):
                    e,i=stack.enter_context(runtime(project,unit,who,c));sessions[who,c]=e;result['instances'].append(i)
                if typ=='device':
                    groups[v['employee']]=v['group'];result['events'].append(v)
                    if len(groups)==2:
                        need(len(set(groups.values()))==1,'MISMATCH_GROUP');
                        for who,c in groups.items():launch(who.lower(),who,c)
                elif typ=='turn':
                    who=v['employee'];c=v['conversation'];need(who in groups,'UNKNOWN_DEVICE');
                    if (who,c) not in sessions:need(v['case']=='dm' and c!=groups[who] and who=='A-sales','SESSION_SCOPE');launch('sales-dm',who,c)
                    answer,obs=turn(sessions[who,c],v);result['turns'].append(obs);p.stdin.write((json.dumps(dict(employee=who,root=v['root'],text=answer))+'\n').encode());p.stdin.flush()
                else:
                    if typ=='case':need(v['case'] not in cases,'DUPLICATE');cases.add(v['case']);v['cumulativeToolCalls']={who:sum(sum(1 for x in e.events if x['type']=='tool/call') for (eid,c),e in sessions.items() if eid==who) for who in groups}
                    if typ=='sql':sql=True
                    result['events'].append(v)
                save()
            need(cases==expected and p.wait(timeout=30)==0,'IM_EXIT');result['imExit']=p.returncode
        need(len(sessions)==3 and len({v['container'] for v in result['instances']})==3,'DSH_INSTANCES');result['outcome']='PASS_FIXTURE';result['dshCleanExitCount']=len(sessions)
    except Exception as e:
        msg=str(e);result['error']=msg if re.fullmatch('[a-zA-Z0-9_@ -]{1,120}',msg) else type(e).__name__;result['at']=stage
    finally:
        if p:
            p.stdin.close();
            try:p.wait(timeout=15)
            except subprocess.TimeoutExpired:p.terminate();p.wait(timeout=12)
            result['imExit']=p.returncode;p.stdout.close()
        mount.rmdir();remaining=subprocess.check_output(['docker','ps','-aq','--filter','label=com.docker.compose.project='+project],text=True).strip();result['projectContainersRemaining']=bool(remaining);result['finished']=datetime.datetime.now().astimezone().isoformat();save()
    print(json.dumps({k:result.get(k) for k in ('outcome','at','error','imExit','projectContainersRemaining')},ensure_ascii=True));return 0 if result['outcome']=='PASS_FIXTURE' and not remaining else 1
if __name__=='__main__':sys.exit(main())
