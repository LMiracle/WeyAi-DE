"""G02-only composition. Key is ephemeral; exported artifacts contain no private material."""
import json,sys,sqlite3
from pathlib import Path
from contextlib import closing
from tempfile import TemporaryDirectory
from hashlib import sha256
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
ROOT=Path(__file__).resolve().parents[3]
sys.path[:0]=[str(ROOT/'de-server/release'),str(ROOT/'de-client/distribution')]
from finance_profile import FinanceProfile
from ledger import Principal,canon

def install(stack, room, computer):
    home=Path(stack.enter_context(TemporaryDirectory(dir='/tmp',prefix='g02-finance-release-')))
    slot=home/'profile';db=home/'control.sqlite';secret=Ed25519PrivateKey.generate();public=secret.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)
    target=dict(tenant='A',employee='A-finance',host='g02-A-finance',instance='g02-A-finance',im=computer)
    # Isolated registration marker. No SSH transport is exercised for this configuration.
    from cryptography.hazmat.primitives.serialization import PublicFormat as PF
    host=Ed25519PrivateKey.generate().public_key().public_bytes(Encoding.OpenSSH, PF.OpenSSH)
    binding='ssh-ed25519:'+sha256(host).hexdigest()
    svc=FinanceProfile(db,target,binding,room,public,slot);seen=svc.digest
    pub=Principal('A','fixture-publisher','publisher');deploy=Principal('A','fixture-deployer','deployer')
    assert not slot.exists();svc.approve(pub,seen);assert not slot.exists();facts=svc.deploy(deploy,seen,secret.sign)
    def no_sign(_):raise AssertionError('REISSUED')
    assert FinanceProfile(db,target,binding,room,public,slot).deploy(deploy,seen,no_sign)==facts
    with closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True)) as c:
        events=c.execute('SELECT event,actor FROM journal ORDER BY id').fetchall()
    record=dict(body=json.loads((slot/'release.json').read_bytes()),public=public.hex(),signature=(slot/'release.sig').read_bytes().hex(),facts=facts,journal=events)
    return json.loads((slot/'seat.json').read_bytes()),(slot,facts),record
