"""Read only approved profile facts. No plaintext memory or employee activation."""
from hashlib import sha256
from pathlib import Path
import json,sys
sys.path.insert(0,'/svc');import tenant_worker as tw
reg=json.load(sys.stdin);p=tw.active_profile(reg);h=lambda b:sha256(b).hexdigest();base=tw.SLOT/reg['digest'];assert (base/'MEMORY.md').read_bytes()==p['memory'].encode() and (base/'SOUL.md').read_bytes()==p['soul'].encode() and (base/'AGENT.md').read_bytes()==p['agent'].encode();print(json.dumps(dict(profile=h((base/'onboarding-config.json').read_bytes()),memory=h(p['memory'].encode()),soul=h(p['soul'].encode()),agent=h(p['agent'].encode()),rules=h(p['rules'].encode()),owner=p['owner'],revision=reg['revision'])))
