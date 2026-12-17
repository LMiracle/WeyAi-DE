"""Run an isolated native group with an offline Windows Ollama transport."""
from pathlib import Path
import sys,os,json,subprocess,hashlib,secrets
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'de-server/sales'))
import sales_model

SCRIPT="""set -eu
mount -t tmpfs -o noswap,size=1536m,nodev,nosuid,mode=1777 tmpfs /tmp
mount -t tmpfs -o noswap,size=64m,nodev,nosuid,mode=0755 tmpfs /run
ip link set lo up
export PATH=/root/.nvm/versions/node/v24.14.1/bin:$PATH
exec /usr/bin/python3 -IB qa/validation/resident-pilot/native_group.py --local
"""

def main():
    folder=Path(__file__).parent/'evidence'/secrets.token_hex(8);folder.mkdir(parents=True)
    paths=['de-client/resident/group_peer.py','de-client/resident/group_turn.py','de-client/resident/model_bridge.py',
           'de-client/group/resident-route.mjs','de-im/migrations/resident-contribution.sql',
           'de-im/patches/employee-resident-siblings.patch','qa/validation/resident-pilot/native_group.py',
           'qa/validation/resident-pilot/native_group_local.py']
    hashes={p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in paths}
    (folder/'start.json').write_text(json.dumps(dict(inputs=hashes,model=sales_model.MODEL,pin=sales_model.PIN)))
    print('run',folder.name,flush=True)
    args=['wsl.exe','-d','Ubuntu-22.04','-u','root','--exec','/usr/bin/env','-i','PATH=/usr/sbin:/usr/bin:/bin','LANG=C.UTF-8','HOME=/tmp','TMPDIR=/tmp','timeout','-k','3','230','unshare','--mount','--propagation','private','--net','--ipc','--pid','--fork','--kill-child','--mount-proc','/bin/bash','-ec',SCRIPT]
    result={'calls':[],'verified':False}
    try:
        with sales_model.local() as local,subprocess.Popen(args,cwd=ROOT,stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,encoding='utf8') as child:
            local.chat_timeout=42
            assert child.stdin and child.stdout
            for line in child.stdout:
                obj=json.loads(line)
                if 'verified' in obj:
                    result['authors']=sorted(obj['verified']);print(obj,flush=True);continue
                k=obj['employee'];assert k in ('A-sales','A-sales2','A-finance') and k not in result['calls']
                result['calls'].append(k)
                answer=local.chat(obj['rows'])
                child.stdin.write(json.dumps(dict(answer=answer))+'\n');child.stdin.flush()
            result['exit']=child.wait(timeout=20)
            assert child.returncode==0 and result['authors']==sorted(result['calls'])==['A-finance','A-sales','A-sales2']
            result['verified']=True
    finally:
        (folder/'result.json').write_text(json.dumps(result))
if __name__=='__main__':main()
