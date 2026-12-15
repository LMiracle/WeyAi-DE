"""Only an exact, identified negative observation may attest that a scoped launch did not start."""
from contextlib import contextmanager,ExitStack,closing
from pathlib import Path
import re,sqlite3

def hex64(v):return type(v) is str and re.fullmatch('[a-f0-9]{64}',v) is not None

def request_ok(q):
    return (type(q) is dict and set(q)=={'format','action','decision','registration','scope_sha256'} and
            q['format']=='de-local-scoped-launch/1' and q['action'] in ('candidate','previous') and
            type(q['decision']) is str and re.fullmatch('[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}',q['decision']) and hex64(q['registration']) and hex64(q['scope_sha256']))

def denial(p,q):
    return bool(request_ok(q) and type(p) is dict and set(p)=={'format','role','decision','registration','approved_scope','observed_scope','started'} and
                p['format']=='de-host-scope-refusal/1' and p['started'] is False and p['decision']==q['decision'] and p['registration']==q['registration'] and p['role']==q['action'] and
                p['approved_scope']==q['scope_sha256'] and hex64(p['observed_scope']) and p['observed_scope']!=p['approved_scope'])

def compare(q,obs):
    if not (request_ok(q) and type(obs) is dict and set(obs)=={'format','registration_sha256','scope_sha256','count','activation_allowed'} and obs['format']=='de-retained-scope/1' and obs['registration_sha256']==q['registration'] and type(obs['count']) is int and obs['count']==2 and obs['activation_allowed'] is False and hex64(obs['scope_sha256'])):raise ValueError('TARGET_SCOPE_UNCONFIRMED')
    if obs['scope_sha256']==q['scope_sha256']:return None
    return dict(format='de-host-scope-refusal/1',role=q['action'],registration=q['registration'],decision=q['decision'],approved_scope=q['scope_sha256'],observed_scope=obs['scope_sha256'],started=False)

@contextmanager
def writer_fence(paths):
    """Exclude SQLite writers (not readers) in fixed order. Never create a DB or change business rows.
    Caller supplies protected, quiescent snapshots; this is not a lock against root renames/filesystem changes.
    """
    with ExitStack() as held:
        for name in paths:
            p=Path(name);c=held.enter_context(closing(sqlite3.connect(p.as_uri()+'?mode=rw',uri=True,timeout=2,isolation_level=None)));c.execute('PRAGMA trusted_schema=OFF');c.execute('BEGIN IMMEDIATE');held.callback(c.rollback)
        yield
