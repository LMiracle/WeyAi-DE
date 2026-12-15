"""Read-only audit of released G02 finance routing (requires Linux Python cryptography)."""
import json,sys
from pathlib import Path
from hashlib import sha256
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
HERE=Path(__file__).resolve().parent;sys.path.insert(0,str(HERE.parent/'g02'))
import verify as g02

def audit(r):
    report=g02.audit(r);run=r['result'];data=run['finance_profile'];body=data['body'];raw=g02.canonical(body);facts=data['facts'];cfg=run['configs']['A-finance'];group=run['room'];sig=bytes.fromhex(data['signature']);pub=bytes.fromhex(data['public'])
    Ed25519PublicKey.from_public_bytes(pub).verify(sig,raw)
    digest=lambda b:sha256(b).hexdigest();assert digest(raw)==facts['review'] and digest(sig)==facts['signature_sha256'] and digest(pub)==facts['root_sha256']==body['root_sha256']
    assert body['format']=='de-finance-group-profile/1' and body['target']==dict(tenant='A',employee='A-finance',im=run['devices']['A-finance'],host='g02-A-finance',instance=cfg['instance']) and cfg['dm'] is None
    assert body['files']=={'seat.json':cfg,'cooperation.json':dict(org='A',group=group,contact='A-sales',audience=['A-sales','A-finance','A-backup','A-peer'])}
    assert facts['scope']=='routing-only' and facts['im_online'] is None and set(facts['files'])==set(body['files'])
    for n,v in body['files'].items():assert digest(g02.canonical(v))==facts['files'][n]==run['seats']['A-finance']['readback_sha256']['/cfg/'+n]
    assert data['journal']==[['staged','catalog'],['approved','fixture-publisher'],['dispatch_reserved','fixture-deployer'],['finance_profile_installed','fixture-deployer']]
    return dict(**report,finance_review=facts['review'],signed_files=sorted(facts['files']),scope='finance routing profile; not code or business data',external_model_calls=0)
if __name__=='__main__':
    assert __debug__;print(json.dumps(audit(json.loads(Path(sys.argv[1]).read_bytes())),ensure_ascii=False,indent=2))
