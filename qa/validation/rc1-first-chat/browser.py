import json,shutil,subprocess as sp
from pathlib import Path
def exercise(origin,grant,im,room,nonce,tmp,rec):
    marker='海棠'+nonce[:4].upper();question='请只回复本次销售活动的代号，不要加标点：'+marker
    args=dict(origin=origin,grant=grant,im=im,room=room,temp=str(tmp),org=rec['roster']['tenant'],emp='A-sales',nonce=nonce,profile=dict(host='A-test-linux',owner='A-backup'),question=question,marker=marker)
    p=sp.run([shutil.which('node'),str(Path(__file__).with_name('ui.mjs'))],input=json.dumps(args).encode(),capture_output=True,timeout=195);v=json.loads(p.stdout);rec['browser']=v
    if p.returncode or v.get('stage')!='done':raise ValueError(v.get('error','BROWSER_FAILED'))
    return v
