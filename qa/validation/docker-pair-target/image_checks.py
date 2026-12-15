"""Pair image invariants only: disposable Docker Desktop volumes, no native server."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / 'de-server/tenant'))
from docker_runtime_docker import BASE_ARGS, CONTEXT, Desktop, ENTRY, LABEL, mount
from docker_target import DockerTarget
from store import Problem, canon

ID = uuid4().hex[:12]
NAME = 'weyde-pair-delta-' + ID
T = dict(tenant=NAME, workspace=NAME, employee='employee', host='host', instance='inst-' + ID)
REV, DIGEST, OWNER = 7, 'd' * 64, 'owner'
SCOPE = dict(target=T, revision=REV, digest=DIGEST)
# Ed25519 public test vector (verification material only). Sessions below are inert strings.
PUB = 'd75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a'
GRANT = dict(SCOPE, public=PUB, owner=OWNER, im_base='http://127.0.0.1:18443',
             model_base='http://127.0.0.1:18444/v1', manage_session='M' * 43, member_session='U' * 43)


def old_candidate_sha():
    return hashlib.sha256((ROOT / 'deploy/docker-employee/candidate.json').read_bytes()).hexdigest()


def test(image, d):
    old = json.loads((ROOT / 'deploy/docker-employee/candidate.json').read_bytes())
    base = d.obj('image', 'inspect', old['tag'])
    assert base['Id'] == old['image_id'] and base['Config']['Labels'][LABEL + 'image'] == 'employee-v1'
    assert image != base['Id']
    im = d.obj('image', 'inspect', image)
    cfg = im['Config']
    assert im['Id'] == image and (im['Os'], im['Architecture']) == ('linux', 'amd64')
    assert cfg['Labels'][LABEL + 'image'] == 'employee-pair-v1' and cfg['Entrypoint'] == list(ENTRY)
    assert not cfg.get('Volumes') and not cfg.get('ExposedPorts')
    print('image pin, platform, label, entrypoint, old tag unchanged')
    before = old_candidate_sha()
    owned_labels = {LABEL + k: T[k] for k in ('tenant', 'employee', 'instance')}
    boot, grant = NAME + '-boot', NAME + '-grant'
    known, relay, peer = {}, None, None

    def labels(role):
        return [v for k, val in dict(owned_labels, **{LABEL + 'role': role}).items()
                for v in ('--label', k + '=' + val)]

    def phase(mode, obj, *, good=True):
        try:
            out = d.obj('run', '--rm', '-i', *BASE_ARGS, '--network=none',
                        *mount(boot, '/boot-data', True), *mount(grant, '/pair-grant', mode != 'provision-pair'),
                        image, mode, raw=canon(obj).encode(), code='IMAGE_HELPER_REFUSED', peer=True)
        except Problem as e:
            assert not good and e.code in ('PAIR_APPROVAL', 'PAIR_SIGNATURE', 'PAIR_BINDING', 'PAIR_EXPIRED',
                                            'PAIR_RECONCILE_REQUIRED', 'IMAGE_HELPER_REFUSED', 'FORMAT')
            return e.code
        assert good, 'unexpected helper success'
        return out

    try:
        for name, role in ((boot, 'boot'), (grant, 'pair')):
            d.exec('volume', 'create', '--driver=local', *labels(role), name)
            known[name] = role
        wrong = dict(GRANT, im_base='http://127.0.0.1:18444')
        assert phase('provision-pair', wrong, good=False) == 'PAIR_APPROVAL'
        assert phase('provision-pair', GRANT) == {'provisioned': True}
        assert phase('provision-pair', GRANT, good=False) == 'PAIR_APPROVAL'
        relay = d.exec('run', '-d', *BASE_ARGS, '--network=none', *labels('relay'),
                       '--entrypoint=/usr/bin/sleep', image, '300').strip().decode('ascii')
        peer = DockerTarget(dict(T, context=CONTEXT, engine_id=d.engine, image_id=image, relay_id=relay,
                                 boot_volume=boot, pair_volume=grant, pair_owner=OWNER, revision=REV, digest=DIGEST))
        call = lambda op, **kw: peer.call(op, T, REV, DIGEST, **kw)
        try:
            call('authorize', public='f' * 64)
        except Problem as exc:
            assert exc.code == 'PAIR_APPROVAL'
        else:
            raise AssertionError('wrong frozen public key passed')
        assert all(not peer._volume(d, role, optional=True) for role in ('signed', 'control', 'state'))
        ack = call('authorize', public=PUB)
        assert ack == dict(authorized=DIGEST, target=T, revision=REV, public=PUB)
        assert call('presence') == {'im_online': None}
        assert peer.describe(T, REV, DIGEST)['state'] == 'not_started'
        print('real adapter authorization without boot, worker or native services; wrong approval rejected before volume writes')

        # Exercise the actual in-image module and exact mounted artifacts. The
        # injected native class is an inert test double; no native routes occur.
        from runpy import run_path  # keep opaque tooling off the command line
        script = (HERE / 'in_image_probe.py').read_bytes()
        for variant in ('read', 'simulate', 'status'):
            ro = variant != 'simulate'
            result = d.exec('run', '--rm', '-i', *BASE_ARGS, '--network=none',
                            *mount(boot, '/boot-data', ro), *mount(grant, '/pair-grant', ro),
                            *mount(peer._vol['signed'], '/signed', True), '--entrypoint=/usr/bin/python3', image,
                            '-IB', '-', variant, raw=script, code='IMAGE_INVARIANTS')
            value = json.loads(result)
            assert value == {'check': variant, 'ok': True}
            print('image invariant:', variant)
    finally:
        if relay:
            ins = d.obj('container', 'inspect', relay)
            assert ins['Id'] == relay and all(ins['Config']['Labels'].get(k) == v for k, v in owned_labels.items())
            d.exec('container', 'stop', '--timeout=1', relay)
            d.exec('container', 'rm', relay)
            assert d.obj('container', 'inspect', relay, allow_missing=True) is None
        if peer:
            for role in ('signed', 'control', 'state'):
                if peer._volume(d, role, optional=True):
                    known[peer._vol[role]] = role
        for name, role in known.items():
            vol = d.obj('volume', 'inspect', name)
            assert vol['Name'] == name and vol['Labels'][LABEL + 'role'] == role
            assert all(vol['Labels'].get(k) == v for k, v in owned_labels.items())
            d.exec('volume', 'rm', name)
            assert d.obj('volume', 'inspect', name, allow_missing=True) is None
        print('only run-owned labeled resources removed and absence verified')
    assert before == old_candidate_sha()


if __name__ == '__main__':
    candidate = json.loads((ROOT / 'deploy/docker-employee/pair-candidate.json').read_bytes())
    assert candidate['context'] == CONTEXT
    test(candidate['image_id'], Desktop(candidate['engine_id']))
