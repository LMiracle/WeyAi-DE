"""Drive the actual DE-Server page inside A02's disposable Chromium sandbox."""
import json
import os
from pathlib import Path
import subprocess as sp
from tempfile import TemporaryDirectory

HERE=Path(__file__).resolve().parent


def drive(root,port,grant,org,employee,digest,mode='native'):
    if (os.getpid()!=1 or os.geteuid()!=0 or not __debug__ or mode not in ('native','partial')
            or not Path(root).resolve().is_relative_to('/tmp')):
        raise ValueError('QA_SCOPE')
    template=(HERE.parent/'a02-web/im_start.sh').read_text()
    source='install -m644 "$here/im_ui_test.py" "$root/im_ui_test.py"'
    assert template.count(source)==1
    with TemporaryDirectory(dir=root,prefix='departure-browser-') as tmp:
        script=Path(tmp)/'browser.sh'; private=Path(tmp)/'root';private.mkdir()
        script.write_text(template.replace(source,f'install -m644 "{HERE / "browser.py"}" "$root/im_ui_test.py"'))
        frame=dict(port=port,grant=grant,org=org,employee=employee,digest=digest,mode=mode)
        p=sp.run(['/usr/bin/unshare','--mount','--propagation','private','--pid','--fork','--kill-child',
                  '/bin/bash',str(script),'browser',str(private)],input=json.dumps(frame).encode(),
                 stdout=sp.PIPE,stderr=sp.DEVNULL,timeout=100,env={'PATH':'/usr/sbin:/usr/bin:/bin','LANG':'C.UTF-8'})
        if not 0<len(p.stdout)<=4096:raise ValueError('DEPARTURE_BROWSER_OUTPUT')
        data=json.loads(p.stdout)
        if p.returncode:
            import re
            stage=data.get('stage','');code=data.get('error','')
            if not all(isinstance(x,str) and re.fullmatch('[A-Za-z_0-9]{1,60}',x) for x in (stage,code)):
                raise ValueError('DEPARTURE_BROWSER_FAILURE')
            raise ValueError('BROWSER_'+stage+'_'+code)
        assert data['state']=='departed' and data['retire_posts']==1 and data['cancel_posts']==0 and data['checks']==6
        return data
