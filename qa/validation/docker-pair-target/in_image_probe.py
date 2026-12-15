"""Runs inside the candidate with no network; prints only named boolean gates."""
import os
from pathlib import Path
import sys
import time
from unittest.mock import Mock, patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

sys.path.insert(0, '/opt/weyai-de/employee')
import seat
import seat_pairing as p
import tenant_pairing_im as native

# RFC 8032 public test vector; no production signer, sessions or fixtures.
KEY = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(
    '9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60'))
RID = 'e' * 32


def request(mode, a, **change):
    t = dict(seat.scope(a), format='de-pair/1' if mode == 'pair' else 'de-pair-status/1',
             request_id=RID, owner=a['owner'], expires=int(time.time()) + 60) | change
    return dict(seat.scope(a), owner=a['owner'], op=mode, ticket=t, signature=KEY.sign(seat.enc(t)).hex())


def reject(mode, req, code):
    try:
        p.run(mode, req)
    except (ValueError, OSError) as e:
        assert str(e) == code, 'unexpected error code'
    else:
        raise AssertionError('unexpected successful pairing response')


def simulate(a):
    im = Mock(manage='M' * 43, member='U' * 43)
    im.pair.return_value = ('computer', 'D' * 43)
    im.direct.return_value = 'room'

    def claimed():
        assert p.ATTEMPT.is_file() and not (seat.BOOT / 'boot.json').exists()

    im.check_principals.side_effect = claimed
    with patch.object(native, 'NativePairing', return_value=im) as factory:
        rq = request('pair', a)
        reject('pair', rq | {'signature': '0' * 128}, 'PAIR_SIGNATURE')
        reject('pair', request('pair', a, expires=int(time.time()) - 1), 'PAIR_EXPIRED')
        reject('pair', request('pair', a, owner='not-owner'), 'PAIR_BINDING')
        reject('pair', request('pair', a, format='de-pair-status/1'), 'PAIR_BINDING')
        factory.assert_not_called()
        assert not p.ATTEMPT.exists()
        # Model a write succeeded but completion publication failed. Only boot
        # and attempt may exist; same signed request must not write again.
        original = p.put_new

        def fail_before_done(path, value):
            if path == p.DONE:
                raise ValueError(p.ERROR)
            return original(path, value)

        with patch.object(p, 'put_new', side_effect=fail_before_done):
            reject('pair', rq, p.ERROR)
        im.check_principals.assert_called_once_with()
        im.pair.assert_called_once_with(RID)
        im.check_assignment.assert_called_once_with('computer', 'D' * 43)
        im.check_recipient.assert_called_once_with()
        im.direct.assert_called_once_with()
        assert p.names(p.GRANT) == p.BASE_NAMES | {'attempt.json'}
        assert p.names(seat.BOOT) == {'boot.json'}
        data = seat.private_read(seat.BOOT / 'boot.json')
        reject('pair', rq, p.ERROR)
        reject('pair', request('pair', a, request_id='f' * 32), p.ERROR)
        factory.assert_called_once()
        assert seat.private_read(seat.BOOT / 'boot.json') == data
        # Finish the test fixture offline using the exact recorded schema. This
        # is not a recovery operation in the image or product.
        original(p.DONE, dict(receipt=p.public_receipt(a, RID, 'computer', 'room'), boot_sha256=seat.sha(data)))
        assert p.run('pair', rq) == p.public_receipt(a, RID, 'computer', 'room')
        factory.assert_called_once()


def status(a):
    def snapshots():
        return {f: (f.stat().st_mtime_ns, seat.sha(seat.private_read(f)))
                for d in (p.GRANT, seat.BOOT) for f in d.iterdir()}

    before = snapshots()
    with patch.object(native, 'NativePairing', side_effect=AssertionError('status contacted native')), \
         patch.object(p, 'put_new', side_effect=AssertionError('status wrote state')):
        q = request('pair_status', a)
        assert p.run('pair_status', q) == p.public_receipt(a, RID, 'computer', 'room')
        reject('pair_status', request('pair_status', a, request_id='f' * 32), p.ERROR)
        reject('pair_status', q | {'signature': '0' * 128}, 'PAIR_SIGNATURE')
    assert before == snapshots()


def main():
    os.umask(0o077)
    a = seat.decode(seat.private_read(p.APPROVAL))
    assert p.GRANT.stat().st_mode & 0o777 == 0o700
    assert p.SESSIONS.stat().st_mode & 0o777 == 0o600
    mode = sys.argv[1]
    if mode == 'read':
        assert p.ro(seat.BOOT) and p.ro(p.GRANT) and not p.names(seat.BOOT)
        reject('pair_status', request('pair_status', a), p.ERROR)
        reject('pair_status', request('pair_status', a, request_id='f' * 32), p.ERROR)
    elif mode == 'simulate':
        simulate(a)
    elif mode == 'status':
        status(a)
    else:
        raise AssertionError('unknown check')
    print(seat.enc({'check': mode, 'ok': True}).decode())


try:
    main()
except BaseException:
    # No traceback, assertions with fixture values, or private file dumps.
    print(seat.enc({'check': sys.argv[1], 'ok': False}).decode())
    sys.exit(1)
