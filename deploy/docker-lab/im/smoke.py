"""Run only against the owned Compose project; never print credential responses."""
import json
from pathlib import Path
import subprocess as sp
import sys
from uuid import uuid4

root = Path(__file__).resolve().parents[3]
base = ['docker', '--context', 'desktop-linux', 'compose', '--env-file', 'deploy/docker-lab/im/compose.vars', '-p', 'weyai-de-lab-r1', '-f', 'deploy/docker-lab/im/compose.yml']


def call(*args, expect=0):
    p = sp.run([*base, *args], cwd=root, stdout=sp.PIPE, stderr=sp.PIPE, check=False, timeout=120)
    if p.returncode != expect:
        # Pairing and bearer values never leave this process. CLI stderr is
        # controlled but Docker failures may include arbitrary context.
        operation = args[4] if args[:1] == ('exec',) and args[3:4] == ('/lab/im-client',) else args[0]
        sys.exit(f'{operation} failed: exit {p.returncode}')
    return p.stdout


def cli(*args):
    return json.loads(call('exec', '-T', 'im', '/lab/im-client', *args))


if __name__ == '__main__':
    call('exec', '-T', '-u', '65534:65534', 'im', '/lab/im-client', 'public-probe')
    assert cli('health') == {'ok': True, 'postgres': True, 'redis': True}
    assert cli('identities') == ['A-backup', 'A-requester']
    paired = cli('pair')
    assert set(paired) == {'computer', 'device_token'} and all(paired.values())
    assert cli('pair') == paired
    assert cli('verify-device') == {'computer': paired['computer'], 'employee': 'A-sales', 'runtime': True}
    # Default smoke keeps chat empty for the parent's first signed-package DM.
    # Explicit opt-in is for a disposable, independently authorized fixture.
    saved = []
    if '--send-probe' in sys.argv:
        marker = 'im-smoke-' + uuid4().hex[:12]
        author = 'A-backup'
        sent = cli('dm', author, marker)
        assert set(sent) == {'room', 'id'}
        row = {**sent, 'author': author, 'body': marker, 'quote': None}
        assert row in cli('history', author, sent['room'])
        saved.append(row)
        call('exec', '-T', 'im', '/lab/im-client', 'history', 'A-requester', sent['room'], expect=1)
    audit = cli('audit')
    ds = [row for row in audit['devices'] if row['id'] == paired['computer']]
    assert len(ds) == 1 and ds[0]['owner'] == 'test-owner' and ds[0]['paired_at']
    aa = next(row for row in audit['assignments'] if row['agent'] == 'A-sales')
    assert aa['computer'] == paired['computer'] and aa['assignment_generation']
    for row in saved:
        assert any(all(sql.get(k) == v for k, v in row.items()) for sql in audit['messages'])
    assert audit['agent_runs'] == audit['llm_calls'] == 0
    if '--restart' in sys.argv:
        call('restart', 'im')
        call('up', '-d', '--no-deps', '--pull', 'never', '--wait', '--wait-timeout', '90', 'im')
        assert cli('pair') == paired
        assert cli('audit')['assignments'] == audit['assignments']
        for row in saved:
            assert row in cli('history', row['author'], row['room'])
    print(json.dumps({'native_api': 'PASS', 'dm_probe': 'PASS' if saved else 'NOT_RUN',
                      'cross_dm_denied': 'PASS' if saved else 'NOT_RUN', 'nonroot_socket': True,
                      'anonymous_denied': True, 'pair_reused': True, 'restart': '--restart' in sys.argv,
                      'messages': saved, 'message_count_sql': len(audit['messages']), 'device': ds[0], 'assignment': aa,
                      'llm_calls': audit['llm_calls'], 'agent_runs': audit['agent_runs'], 'web_ui': 'NOT_RUN'}, ensure_ascii=False))
