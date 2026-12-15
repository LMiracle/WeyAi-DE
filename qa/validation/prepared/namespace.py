# Render only two fixed changes to the frozen QA launcher inside the private PID namespace.
import hashlib,os,re,sys
from pathlib import Path
if __name__=='__main__':
    assert os.getpid()==1 and re.fullmatch(r'[a-f0-9]{16}',sys.argv[1])
    data=Path('qa/validation/recovery/isolated.sh').read_bytes();assert hashlib.sha256(data).hexdigest()=='072465afe0b70e123098eb650e9dcb1829835435b4167ebd07b465ecedd71b2f'
    s=data.decode();old='lane=$project/qa/validation/recovery;';assert s.count(old)==1;s=s.replace(old,'lane=$project/qa/validation/prepared;');old='cp "$src"/{host.ts,http.mjs}';assert s.count(old)==1;s=s.replace(old,'cp "$project/de-client/conversation/current-authority.mjs" "$M/test/"\n'+old)
    os.execv('/bin/bash',['/bin/bash','--noprofile','--norc','-c',s,'prepared',sys.argv[1]])
