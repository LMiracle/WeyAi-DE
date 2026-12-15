"""Single local trial approval and install; no fallback copy, force option or automatic retry."""
import argparse
import json
from pathlib import Path
import re
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from lab import read_status, require_installed
from lab_resources import ROOT,run,service,require


def record(path, obj):
    with path.open('x',encoding='utf8') as f: json.dump(obj,f,ensure_ascii=False,indent=2);f.write('\n')


def go(evidence, pin):
    dest=Path(evidence).resolve();require(dest.parent==ROOT/'qa/evidence' and re.fullmatch('docker-three-end-[a-f0-9]{16}',dest.name) and dest.is_dir(),'EVIDENCE')
    before=read_status();require(before['digest']==pin,'CANDIDATE_CHANGED');srv,seat=(service(x) for x in ('server','release-target'))
    def ctl(*args):return json.loads(run(['exec',srv,'/usr/bin/python3','-IB','/lab/server.py',*args],timeout=220))
    def obs(*args):return json.loads(run(['exec',seat,'/usr/bin/python3','-IB','/lab/observe.py',*args],timeout=75))
    if before['deployment']=='installed_verified':
        require_installed(before);print('Already installed (no action):',pin);return
    require(before['deployment'] is None,'PENDING_RECONCILE_DO_NOT_REDEPLOY')
    pre=ctl('preflight') if before['approved_by'] is None else before
    empty=obs('empty');require(empty=={'entries':[],'uid':65534,'gid':65534},'DIRTY_SEAT')
    record(dest/'release-before.json',{'view':pre,'journal':ctl('journal'),'seat':empty})
    if before['approved_by'] is None:
        record(dest/'release-approval-intent.json',{'digest':pin,'target':before['target']});approved=ctl('approve',pin);after=ctl('status');require(after['approved_by']=='docker-lab-publisher-A' and after['digest']==pin and after['deployment'] is None,'APPROVAL');record(dest/'release-approved.json',{'response':approved,'readback':after})
    record(dest/'release-install-intent.json',{'digest':pin,'binding':before['binding']});installed=ctl('deploy',pin);after=ctl('status');require_installed(after);require(after['digest']==pin and after['binding']==before['binding'],'INSTALL_TARGET');record(dest/'release-installed.json',{'response':installed,'readback':after,'journal':ctl('journal'),'seat':obs('seat',pin)})
    print('Verified DE-Server deployment:',pin,after['deployment'])


if __name__=='__main__':
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('evidence');a.add_argument('digest');args=a.parse_args();go(args.evidence,args.digest)
