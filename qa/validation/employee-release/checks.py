"""Black-box assertions, separate from product. Called by run.py in an isolated Linux container."""
import hashlib
import json
from pathlib import Path
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import zipfile

APP = ('employee.py', 'engine.py')
META = ('manifest.json', 'manifest.sig')
RUNTIME = Path('/runtime.zip')
PKG = Path('/employee.zip')
ROOT = Path('/root.der')
CLI = '/trusted/release.py'
TARGET = dict(tenant='A', employee='A-sales', host='A-test-linux', instance='inst-sales-01', im='fixture-im-sales')
ZIP_PIN = '46667ef70cb0380ed8fa4354629bfc822de5bb2773ea21a40959909bfbe9fa3b'
MAN_PIN = 'cddf6209418dc7a5fa35ca55f81419ca8348fd576fe328772de8fc7015b65d63'

def sha(b):
    return hashlib.sha256(b).hexdigest()

def main(mode, tmp):
    stages = {}
    def command(label, args, error=None):
        r = subprocess.run(['/usr/bin/python3', '-I', '-B', CLI, *map(str, args)], capture_output=True, timeout=45)
        result = json.loads(r.stdout)
        assert r.returncode == (2 if error else 0) and (not error or result == {'error': error}), (label, r.returncode, result, r.stderr)
        stages[label] = {'exit': r.returncode, 'response': result}
    seat = tmp / 'seat'; seat.mkdir(); active = seat / 'active'
    # Preserve bytes of a real v1 install across separate network-none hosts without relying on
    # Linux directory rename semantics on a Docker Desktop Windows bind mount. No verifier stubs.
    snapshot = Path('/snapshot')
    if mode in ('capture-v1', 'replay'):
        v1 = subprocess.run(['/usr/bin/python3', '-I', '-B', '/trusted/v1.py', 'install', str(RUNTIME), '/v1.der', '/v1-seat.json', str(seat)], capture_output=True, timeout=60)
        assert v1.returncode == 0, (v1.returncode, v1.stdout, v1.stderr)
        v1receipt = json.loads(v1.stdout)
        assert v1receipt['manifest_sha256'] == MAN_PIN and v1receipt['target'] == TARGET
        vm = (active / 'manifest.json').read_bytes()
        assert sha(vm) == MAN_PIN
        if mode == 'capture-v1':
            for index, n in enumerate(sorted(json.loads(vm)['files'])):
                shutil.copyfile(active / n, snapshot / str(index))
            for n in META:
                shutil.copyfile(active / n, snapshot / n)
            print(json.dumps(dict(exit=v1.returncode, response=v1receipt)))
            return
        stages['fresh-v1-install'] = dict(exit=v1.returncode, response=v1receipt)
    else:
        vm = (snapshot / 'manifest.json').read_bytes()
        assert sha(vm) == MAN_PIN
        for index, n in enumerate(sorted(json.loads(vm)['files'])):
            dest = active / n; dest.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(snapshot / str(index), dest)
        for n in META:
            shutil.copyfile(snapshot / n, active / n)
    assert sha((active / 'manifest.json').read_bytes()) == MAN_PIN
    with zipfile.ZipFile(PKG) as z:
        names = z.namelist(); entries = [z.getinfo(n) for n in names]; values = {n: z.read(n) for n in names}
        assert len(names) == len(set(names)) == 4 and set(names) == set(APP + META)
    files = {n: (Path('/inputs') / n).read_bytes() for n in APP}
    assert all(values[n] == files[n] for n in APP)
    manifest = json.loads(values['manifest.json'])
    assert manifest == dict(format='de-employee-companion/1', runtime_sha256=ZIP_PIN, runtime_manifest_sha256=MAN_PIN,
                            target=TARGET, modelRef='A-sales/chat', files={n: sha(b) for n, b in files.items()})
    def install(label, error=None, runtime=RUNTIME, pkg=PKG, root=ROOT):
        command(label, ['install', runtime, pkg, root, seat], error)
        if error and error != 'APP_EXISTS':
            assert {p.name for p in seat.iterdir()} == {'active'}
    if mode == 'other-host':
        assert socket.gethostname() != TARGET['host']
        install('wrong-kernel-hostname', 'HOST')
    else:
        assert socket.gethostname() == TARGET['host']
        install('install-identical-artifacts')
        got = {p.name: p.read_bytes() for p in (seat / 'app').iterdir()}
        assert got == values and all((seat / 'app' / n).stat().st_mode & 0o222 == 0 for n in got)
        if mode == 'matrix':
            install('occupied-app-unchanged', 'APP_EXISTS')
            assert got == {p.name: p.read_bytes() for p in (seat / 'app').iterdir()}
            (seat / 'app').rename(tmp / 'installed')
            bad = tmp / 'wrong.zip'
            # Match the original byte count: refusal must reach the digest check, not just a size guard.
            with bad.open('wb') as f:
                f.write(b'not the pinned runtime'); f.truncate(RUNTIME.stat().st_size)
            assert bad.stat().st_size == RUNTIME.stat().st_size
            install('wrong-runtime', 'RUNTIME_PIN', runtime=bad)
            out = tmp / 'out'; out.mkdir()
            command('issue-wrong-runtime', ['issue', bad, '/inputs', out], 'RUNTIME_PIN'); assert not list(out.iterdir())
            src = tmp / 'src'; src.mkdir(); (src / APP[0]).symlink_to('/inputs/' + APP[0]); (src / APP[1]).write_bytes(files[APP[1]])
            command('issue-source-link', ['issue', RUNTIME, src, out], 'SOURCE'); assert not list(out.iterdir())
            wrongroot = tmp / 'other.der'; key = tmp / 'private.pem'
            def openssl(*args):
                subprocess.run(['/usr/bin/openssl', *map(str, args)], check=True, capture_output=True)
            openssl('genpkey', '-algorithm', 'ED25519', '-out', key)
            openssl('pkey', '-in', key, '-pubout', '-outform', 'DER', '-out', wrongroot)
            install('foreign-root', 'SIGNATURE', root=wrongroot)
            def edit(replacements, extra=None):
                with zipfile.ZipFile(bad, 'w') as z:
                    for i in entries:
                        z.writestr(i, replacements.get(i.filename, values[i.filename]))
                    if extra:
                        z.writestr(extra, b'unlisted')
            edit({APP[1]: files[APP[1]] + b'#changed'})
            install('changed-issued-engine', 'PAYLOAD', pkg=bad)
            edit({}, extra='unlisted.txt'); install('extra-member', 'MEMBERS', pkg=bad)
            edit({'manifest.sig': bytes(64)}); install('altered-signature', 'SIGNATURE', pkg=bad)
            for field, value in [('modelRef', 'B-other/chat'), ('target', dict(TARGET, instance='other')), ('runtime_sha256', '0' * 64)]:
                # New valid QA signature (the verifier receives its corresponding independently supplied trust anchor).
                raw = json.dumps(dict(manifest, **{field: value}), sort_keys=True, separators=(',', ':')).encode()
                msg = tmp / 'signed.json'; sig = tmp / 'sig'; msg.write_bytes(raw)
                openssl('pkeyutl', '-sign', '-rawin', '-inkey', key, '-in', msg, '-out', sig)
                edit({'manifest.json': raw, 'manifest.sig': sig.read_bytes()})
                install('valid-signature-wrong-' + field, 'BINDING', pkg=bad, root=wrongroot)
            am = active / 'manifest.json'; am.chmod(0o600); old = am.read_bytes(); am.write_bytes(old + b' ')
            install('altered-active-manifest', 'ACTIVE_MANIFEST'); am.write_bytes(old)
            av = json.loads(old); addon = min((active / n for n in av['files']), key=lambda p: p.stat().st_size)
            addon.chmod(0o600)
            with addon.open('r+b') as f:
                first = f.read(1); f.seek(0); f.write(bytes([first[0] ^ 1]))
            install('altered-active-runtime-member', 'ACTIVE_PAYLOAD')
    print(json.dumps(dict(host=socket.gethostname(), mode=mode, checks=stages, package_sha256=sha(PKG.read_bytes()),
                          app_files={n: sha(b) for n, b in files.items()}), sort_keys=True))

if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as d:
        main(sys.argv[1], Path(d))
