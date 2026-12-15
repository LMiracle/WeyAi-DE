"""Read-only preflight: python3 -IB qa/validation/g01/g_im_check.py (no services)."""
import ast
import importlib.util
import os
from pathlib import Path
import re
import shutil
import subprocess as sp
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
PIN = 'c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b'
CACHE = REPO / 'de-im/.t02-cache'
REVIEW = HERE.parent / 'group-review'


def main():
    spec = importlib.util.spec_from_file_location('g_im', HERE / 'g_im.py')
    im = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(im)
    helper = im._a02_helpers()
    outputs = {}
    target = Path('/tmp/g01-check-not-written')

    def write(dst, text, **_):
        assert dst.parent == target and dst.name in ('host.fixture', 'resident.sh')
        outputs[dst.name] = text

    def copy(src, dst):
        write(dst, src.read_text(encoding='utf-8'))

    read_text = Path.read_text

    def read(src, *args, **kwargs):
        if src.parent == target:
            return outputs[src.name]
        return read_text(src, *args, **kwargs)

    with patch.object(Path, 'read_text', read), patch.object(Path, 'write_text', write), \
         patch.object(helper.shutil, 'copyfile', copy):
        im._prepare(helper, target)
    host, sh = outputs['host.fixture'], outputs['resident.sh']
    ops = (REVIEW / 'isolated.sh').read_text(encoding='utf-8')
    roster = ast.parse((REVIEW / 'materialize.py').read_text(encoding='utf-8'))
    assert any(isinstance(n, ast.For) and isinstance(n.iter, ast.Tuple)
               and ast.literal_eval(n.iter) == im.AGENTS for n in ast.walk(roster))
    for name in ('git apply --check', 'git apply "$project/de-im/patches/employee-conditional-send.patch"',
                 'de-im/migrations/group-clock.sql'):
        assert name in ops and name in sh
    assert sh.index('stage=frozen_cache') < sh.index('stage=group_downstream') < sh.index('stage=postgres')
    assert sh.index('git apply --check') < sh.index('git apply "$project/de-im/') < sh.index('stage=postgres')
    assert 'startRealtimeOutboxWorker(); startScheduler()' in host
    assert host.index('await ensureSchemaOnce()') < host.index('pool.query(readFileSync(') < host.index('app.listen(')
    assert host.index('await sub.subscribe(CH_MESSAGE_NEW)') < host.index('app.listen(')
    assert '"test-owner", "A-backup", "A-peer"' in host and '"A-sales", "A-finance"' in host
    assert "JSON.stringify({port:a.port, sessions})" in host
    assert not any(s in host for s in ('A-requester', 'A-viewer'))
    # Reapply the actual A02 host replacements in memory, without unpacking
    # anything or running the launcher. This checks all anchors, not a copy.
    weekly_ui = REPO / 'qa/spikes/weekly-ui'
    ui_host = host
    ui_overlay = ast.parse((weekly_ui / 'overlay.py').read_text(encoding='utf-8'))
    for node in ui_overlay.body:
        if not isinstance(node, ast.Expr) or not isinstance(node.value, ast.Call):
            continue
        call = node.value
        if not isinstance(call.func, ast.Name) or call.func.id != 'replace':
            continue
        filename, anchor, replacement = map(ast.literal_eval, call.args)
        if filename == 'host.ts':
            assert ui_host.count(anchor) == 1, anchor
            ui_host = ui_host.replace(anchor, replacement, 1)
    assert 'attachWebSocket(server)' in ui_host
    assert helper._assets()
    git = ['git', '--no-optional-locks', '-C', str(CACHE / 'upstream')]
    env = {**os.environ, 'GIT_NO_LAZY_FETCH': '1', 'GIT_TERMINAL_PROMPT': '0'}
    assert sp.check_output([*git, 'rev-parse', 'v0.18.10^{commit}'], env=env, text=True).strip() == PIN
    ui = weekly_ui / 'work/source'
    paths = ((ui, 'src/desktop/ChatPane.tsx'), (ui, 'src/components/RichInput.tsx'),
             (CACHE / 'runtime', 'server/src/agents/cli.ts'),
             (CACHE / 'runtime', 'server/src/api/router.ts'))
    imports = [src[:-3] + '.ts' for src in re.findall(r"from '\./(server/src/[^']+\.js)'", ui_host)]
    paths += tuple((CACHE / 'runtime', src) for src in imports)
    for root, rel in paths:
        entry = sp.check_output([*git, 'ls-tree', PIN, '--', rel], env=env, text=True).split()
        blob = sp.check_output([*git, 'hash-object', '--no-filters', str(root / rel)], env=env, text=True).strip()
        assert entry[:3] == ['100644', 'blob', blob], rel
    assert "const token = entry.kind === 'all' ? 'all' : entry.p.id" in (ui / 'src/desktop/ChatPane.tsx').read_text(encoding='utf-8')
    assert 'out += `@${mentionId}`' in (ui / 'src/components/RichInput.tsx').read_text(encoding='utf-8')
    assert im.mention('A-peer') == '@A-peer' and im.mention('A-finance') == '@A-finance'
    for bad in ('test-owner', '@A-peer', 'A-peer '):
        try:
            im.mention(bad)
        except RuntimeError:
            pass
        else:
            raise AssertionError('mention should reject noncanonical input')
    sp.run(['git', '-C', str(CACHE / 'runtime'), 'apply', '--check',
            str(REPO / 'de-im/patches/employee-conditional-send.patch')], check=True, env=env)
    sp.run(['bash', '-n'], input=sh.encode('utf-8'), check=True)
    node = shutil.which('node')
    if node:
        sp.run([node, '--check', '--input-type=module'], input=ui_host.encode('utf-8'), check=True)
    print('G01 static preflight: imports, pinned blobs/mention, patch check and overlay syntax OK; '
          f'Node syntax {"OK" if node else "not run"}; no services run')


if __name__ == '__main__':
    main()
