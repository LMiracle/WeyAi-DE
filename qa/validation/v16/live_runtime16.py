import sys,subprocess
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[3]/'de-server/sales'))
import sales_model
with sales_model.local() as local:
    assert 'qwen3:4b' in [m['name'] for m in local.request('/api/tags')['models']]
    subprocess.run(['docker','run','--rm','--cap-drop=ALL','--security-opt=no-new-privileges','--read-only','--tmpfs','/tmp:mode=1777,size=256m','--pids-limit=128','-v',str(Path(__file__).resolve().parents[3]/'de-client/runtime16/runtime16.py')+':/app/runtime16/runtime16.py:ro','-v',str(Path(__file__).resolve().parents[3]/'de-client/runtime16/local_provider.py')+':/app/runtime16/local_provider.py:ro','-v',str(Path(__file__).with_name('probe_runtime16.py'))+':/app/runtime16/probe_runtime16.py:ro','weyai-de16-dsh:qa','--live',str(local.port)],check=True)
