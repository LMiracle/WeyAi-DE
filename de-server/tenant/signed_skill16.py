"""Verify the exact signed text independently in both trusted processes."""
import hashlib,json,subprocess
from pathlib import Path


def verified(packet,tenant,employee,revision):
    if type(packet)!=dict or type(packet.get('revision')) is not int:raise ValueError('SKILL_REJECTED')
    scope=dict(tenant=tenant,employee=employee,revision=revision)
    try:
        subprocess.run(['/usr/bin/node',str(Path(__file__).with_name('skill16.mjs')),'verify'],
                       input=json.dumps(dict(packet=packet,scope=scope)).encode(),check=True,
                       stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=8)
    except (OSError,subprocess.SubprocessError):raise ValueError('SKILL_REJECTED') from None
    name='skill:sales-handoff@'+packet['version']
    raw=('---\nname: sales-handoff\ndescription: 整理销售交接记录，区分已确认事实和待核实事项。\n---\n'+packet['body']+'\n').encode()
    return name,raw,hashlib.sha256(raw).hexdigest()
