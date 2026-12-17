import subprocess,sys
from pathlib import Path
root=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(root/'de-server/sales'))
import sales_model
with sales_model.local() as local:
    subprocess.run(['docker','run','--rm','--read-only','--cap-drop=ALL','--security-opt=no-new-privileges','--tmpfs','/tmp:mode=1777,noexec,size=256m','--pids-limit=128','--entrypoint','/usr/bin/python3','-v',str(Path(__file__).with_name('resident_native16.py'))+':/check.py:ro','weyai-de16-worker:p0qa','-B','/check.py',str(local.port)],check=True)
