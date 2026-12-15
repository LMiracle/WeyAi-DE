"""Real Linux/amd64 Docker smoke. Only random, this-run native IM/employee resources."""
import json
from pathlib import Path
import re
import subprocess as sp
import sys
import time
from uuid import uuid4

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / 'de-server/tenant'))
from store import Problem, canon, digest
from docker_target import DockerTarget

D = ('docker', '--context', 'desktop-linux')
IM = 'sha256:e06b554e40ed2bc91abea636478ab760911b5d1d8ad10d9335019a4bedd3510e'
CANDIDATE = json.loads((ROOT / 'deploy/docker-employee/candidate.json').read_bytes())
IMAGE = CANDIDATE['image_id']
RID = 'de-docker-smoke-' + uuid4().hex[:16]
EXPECTED = 'Acknowledged by the isolated employee.'
PHASE = 'initial'


def dc(*args, raw=None, allow=False):
    out = sp.run((*D, *args), input=raw or b'', capture_output=True, timeout=95, check=False)
    if out.returncode and not allow:
        raise RuntimeError(f'DOCKER_SMOKE_{PHASE}:{args[0]}:{out.returncode}')
    return out.stdout


def j(*args, **kw):
    return json.loads(dc(*args, **kw))


def eventually(fn, seconds=45):
    limit = time.monotonic() + seconds
    while time.monotonic() < limit:
        val = fn()
        if val:
            return val
        time.sleep(.5)
    raise AssertionError(f'SMOKE_TIMEOUT_{PHASE}')


def phase(value):
    global PHASE
    PHASE = value
    print('phase', value, flush=True)


def main():
    target = dict(tenant=RID, workspace='A', employee='A-sales', host='docker-smoke-host', instance='inst-' + RID)
    prefix = {f'com.weyai.de.{k}': target[k] for k in ('tenant', 'employee', 'instance')}
    runlabel = 'com.weyai.de.smoke=' + RID
    owned_ids, owned_volumes = set(), set()
    key = Ed25519PrivateKey.generate()
    public = key.public_key().public_bytes_raw().hex()
    cfg = dict(format='de-onboarding-config/1', tenant=target['tenant'], workspace=target['workspace'],
               employee=target['employee'], revision=1,
               profile=dict(name='Synthetic clerk', host=target['host'], owner='A-backup', groups=[], skills=[], plugins=[],
                            soul='Help the owner.', agent='Answer plainly.', rules='Text only.', memory='SMOKE_PRIVATE_SEED'))
    sha = digest(canon(cfg).encode())
    body = dict(format='de-signed-onboarding/1', target=target, config=cfg, config_sha256=sha)
    sign = lambda data: key.sign(canon(data).encode()).hex()
    a = (target, 1, sha)

    def labs(role):
        return [x for key, val in dict(prefix, **{'com.weyai.de.role': role}).items() for x in ('--label', key + '=' + val)]

    def container(*args):
        full = dc(*args).strip().decode()
        assert re.fullmatch('[a-f0-9]{64}', full)
        owned_ids.add(full)
        return full

    def volume(suffix, role):
        name = RID + '-' + suffix
        assert dc('volume','inspect',name,allow=True).strip() == b'[]'
        assert dc('volume','create','--label',runlabel,*labs(role),name).strip().decode() == name
        owned_volumes.add(name)
        return name

    def cli(*args, raw=None):
        return j('exec', '-i', im, '/lab/im-client', *args, raw=raw)

    def reject(code, fn, *args, **kw):
        try:
            fn(*args, **kw)
        except Problem as exc:
            assert exc.code == code, (PHASE, exc.code, code)
        else:
            raise AssertionError('EXPECTED_REJECTION_' + code)

    def dm(text):
        sent = cli('dm', 'A-backup', text)
        assert sent['room'] == room
        def read():
            matches = [m for m in cli('history','A-backup',room) if m.get('quote') == sent['id']]
            if not matches:
                return None
            assert len(matches) == 1 and matches[0]['author'] == target['employee'] and matches[0]['body'] == EXPECTED
            return matches[0]['id']
        return eventually(read, 75)

    try:
        phase('provision_private_native_relay')
        imstate, wire, boot = volume('imstate', 'smoke-imstate'), volume('wire', 'smoke-wire'), volume('boot', 'boot')
        im = container('run','-d','--name',RID+'-im','--label',runlabel,*labs('smoke-im'),'--network=none','--read-only','--init',
                       '--pull=never','--log-driver=none','--cap-drop=ALL','--cap-add=CHOWN','--cap-add=FOWNER',
                       '--cap-add=DAC_OVERRIDE','--cap-add=SETUID','--cap-add=SETGID','--cap-add=KILL',
                       '--security-opt=no-new-privileges:true','--tmpfs','/run:mode=0755,noexec,nosuid,nodev',
                       '--tmpfs','/tmp:mode=1777,noexec,nosuid,nodev','--mount',f'type=volume,source={wire},target=/imwire',
                       '--mount',f'type=volume,source={imstate},target=/state',IM,'/bin/bash','/lab/run.sh')
        def im_ready():
            return dc('exec',im,'/lab/im-client','health',allow=True).strip()
        eventually(im_ready, 90)
        pair = cli('pair')
        room = j('exec','-i','-u','11001:11001',im,'/usr/bin/node',raw=(HERE/'smoke_dm.cjs').read_bytes())['room']
        # The relay source is public fixture code; use node -e, not a host bind or Docker cp.
        relay = container('run','-d','--name',RID+'-relay','--label',runlabel,*labs('relay'),
                          '--network=none','--read-only','--init','--user=11001:11001','--pull=never','--cap-drop=ALL',
                          '--security-opt=no-new-privileges:true','--log-driver=none',
                          '--mount',f'type=volume,source={wire},target=/imwire,readonly',IM,'/usr/bin/node','-e',
                          (HERE/'smoke_relay.cjs').read_text(encoding='utf-8'))
        assert j('container','inspect',relay)[0]['State']['Running']
        secret = dict(target=target, revision=1, digest=sha, public=public, computer=pair['computer'], room=room,
                      device_token=pair['device_token'], im_base='http://127.0.0.1:18443', model_base='http://127.0.0.1:18444/v1')
        assert j('run','--rm','-i','--label',runlabel,'--network=none','--read-only','--pull=never','--cap-drop=ALL',
                 '--log-driver=none','--security-opt=no-new-privileges:true','--mount',f'type=volume,source={boot},target=/boot-data,volume-nocopy',
                 IMAGE,'provision',raw=canon(secret).encode()) == {'provisioned': True}
        binding = dict(target, context='desktop-linux', engine_id=CANDIDATE['engine_id'], image_id=IMAGE,
                       relay_id=relay, boot_volume=boot, revision=1, digest=sha)
        peer = DockerTarget(binding)
        owned_volumes.update(peer._vol[k] for k in ('signed','control','state'))
        phase('signed_install')
        before = peer.describe(*a)
        assert before['container_id'] is None and before['state_volume']
        reject('BOOT_BINDING', peer.call, 'authorize', *a, public='0'*64)
        assert peer.call('authorize', *a, public=public)['public'] == public
        reject('SIGNATURE', peer.call, 'apply', *a, body=body, signature='0'*128)
        receipt = peer.call('apply', *a, body=body, signature=sign(body))
        assert peer.call('inspect', *a) == receipt and receipt['config_sha256'] == sha
        assert peer.call('presence', *a) == {'im_online': None}
        assert peer.describe(*a)['container_id'] is None
        phase('signed_start_and_native_presence')
        ticket = dict(format='de-activate/1', target=target, revision=1, digest=sha, computer=pair['computer'],
                      room=room, request_id=uuid4().hex, expires=int(time.time())+65)
        reject('ACTIVATION_SIGNATURE', peer.call, 'activate', *a, ticket=ticket, signature='0'*128)
        altered = dict(ticket, room='other-room')
        reject('ACTIVATION_BINDING', peer.call, 'activate', *a, ticket=altered, signature=sign(altered))
        ack = peer.call('activate', *a, ticket=ticket, signature=sign(ticket))
        assert ack == dict(state='start_requested', digest=sha)
        assert peer.call('activate', *a, ticket=ticket, signature=sign(ticket)) == ack
        old = peer.describe(*a)['container_id']
        owned_ids.add(old)
        pr = eventually(lambda: (v if (v := peer.call('presence', *a))['im_online'] is True else None))
        assert pr['computer'] == pair['computer'] and pr['room'] == room and pr['heartbeat']
        ins = j('container','inspect',old)[0]
        for obj in (ins['Config'], ins['HostConfig']):
            assert secret['device_token'] not in canon(obj)
        # DSH UID cannot read the boot file; the original native owner chat is real.
        dc('exec','--user=65534:65534',old,'/usr/bin/python3','-IBc',
           'from pathlib import Path; import os; assert not os.access("/boot-data/boot.json",os.R_OK); assert not Path("/mnt").exists()')
        reply1 = dm('First Docker transport check.')
        phase('checked_replace_and_native_presence')
        reject('DOCKER_EXPECTED_ID', peer.replace, *a, 'f'*64)
        result = peer.replace(*a, old)
        worker = result['container_id']
        owned_ids.add(worker)
        assert result == dict(old_id=old, container_id=worker, digest=sha, state='start_requested') and worker != old
        assert j('container','inspect',old,allow=True) == []
        assert peer.describe(*a)['state_volume'] == before['state_volume']
        reject('DOCKER_EXPECTED_ID', peer.replace, *a, old)
        reject('ACTIVATION_RECONCILE', peer.call, 'activate', *a, ticket=ticket, signature=sign(ticket))
        assert eventually(lambda: peer.call('presence', *a) == pr)
        reply2 = dm('Second Docker transport check.')
        assert reply2 != reply1 and cli('pair') == pair
        phase('manual_restart_denied')
        dc('stop','--timeout=5',worker)
        assert peer.call('presence', *a) == {'im_online': None}
        dc('start',worker)
        eventually(lambda: not j('container','inspect',worker)[0]['State']['Running'])
        assert peer.call('presence', *a) == {'im_online': None}
        reject('DOCKER_CONTAINER_DRIFT', peer.replace, *a, worker)
        return dict(result='passed', image_id=IMAGE, run=RID, old_id=old, container_id=worker,
                    digest=sha, state_volume=before['state_volume'], native_heartbeat=True, signed_install=True,
                    quoted_model_replies=2, one_native_device=True, stale_replace_denied=True,
                    restart_denied=True, credential_not_in_metadata=True)
    finally:
        for full in dc('container','ls','-aq','--no-trunc','--filter','label=com.weyai.de.tenant='+RID).decode().split():
            if re.fullmatch('[a-f0-9]{64}', full):
                owned_ids.add(full)
        for full in owned_ids:
            ins = j('container','inspect',full,allow=True)
            if ins and ins[0]['Id'] == full and (ins[0]['Config'].get('Labels') or {}).get('com.weyai.de.tenant') == RID:
                dc('rm','-f',full)
        for name in owned_volumes:
            ins = j('volume','inspect',name,allow=True)
            if ins and ins[0]['Name'] == name and (ins[0].get('Labels') or {}).get('com.weyai.de.tenant') == RID:
                dc('volume','rm',name)
        assert not dc('container','ls','-aq','--filter','label=com.weyai.de.tenant='+RID).strip()
        assert not dc('volume','ls','-q','--filter','label=com.weyai.de.tenant='+RID).strip()
        print('cleanup empty', RID, flush=True)


if __name__ == '__main__':
    print(json.dumps(main(), sort_keys=True), flush=True)
