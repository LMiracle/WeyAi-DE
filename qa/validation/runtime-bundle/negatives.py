import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from sandbox import DB,HERE,PRODUCT,new_run,sandbox

if __name__=='__main__':
    out=new_run(); mounts=[(HERE/'negative.py','/negative.py',False),(DB,'/approved.sqlite',False)]
    if (PRODUCT/'install.py').is_file(): mounts.append((PRODUCT/'install.py','/installer.py',False))
    rc=sandbox(out,'negative',mounts,['/negative.py']);print(out,'exit',rc);sys.exit(rc)
