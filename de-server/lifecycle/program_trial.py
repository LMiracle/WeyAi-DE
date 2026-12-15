"""One-shot selector for a dedicated offline trial. Not an employee service manager.

The trusted caller supplies pins and an isolated process observer. Its only writable
resource is a NEW selector database under the private operator-owned directory.
There is deliberately no operation to replay a pending turn or enable an employee.
"""
from contextlib import closing
import json
import os
from pathlib import Path
import re
import sqlite3

class Refused(ValueError):
    pass

class TargetScopeDeclined(Exception):
    def __init__(self,proof):
        super().__init__('TARGET_SCOPE_CHANGED');self.proof=proof

def need(value, code):
    if not value:
        raise Refused(code)

def encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(',', ':'), allow_nan=False)

class Slots:
    def __init__(self, root, registration):
        need(type(registration) is dict and set(registration)=={'previous','candidate'}, 'REGISTRATION')
        for p in registration.values():
            need(type(p) is dict and set(p)=={'sha256','version'} and type(p['sha256']) is str and re.fullmatch('[a-f0-9]{64}',p['sha256']) and type(p['version']) is str and re.fullmatch(r'[0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,5}(?:-[a-z]{1,10}\.[0-9]{1,5})?',p['version']), 'PROGRAM_PIN')
        need(all(registration['previous'][k]!=registration['candidate'][k] for k in ('sha256','version')), 'ALIASED_PROGRAMS')
        self.registration=encode(registration)
        root=Path(root);need(root.is_absolute() and root.resolve(strict=True)==root and root.is_dir(),'PRIVATE_ROOT')
        self.path=root/'program-trial.sqlite'

    def _connect(self,mode):
        need(self.path.resolve(strict=True)==self.path and self.path.is_file() and self.path.stat().st_nlink==1,'SELECTOR_FILE')
        db=sqlite3.connect(self.path.as_uri()+'?mode='+mode,uri=True,timeout=4)
        db.execute('PRAGMA trusted_schema=OFF')
        return db

    def prepare(self):
        try: fd=os.open(self.path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
        except FileExistsError: raise Refused('TRIAL_ALREADY_EXISTS') from None
        os.close(fd)  # If provisioning is interrupted, do not recreate the consumed slot.
        with closing(self._connect('rw')) as db, db:
            db.execute('CREATE TABLE trial (id INTEGER PRIMARY KEY CHECK(id=1), registration TEXT NOT NULL, phase TEXT NOT NULL, selected TEXT NOT NULL, observations TEXT NOT NULL)')
            db.execute('INSERT INTO trial VALUES(1,?,?,?,?)',(self.registration,'prepared','previous','[]'))

    def inspect(self):
        with closing(self._connect('ro')) as db:
            row=db.execute('SELECT registration,phase,selected,observations FROM trial WHERE id=1').fetchone()
        need(row and row[0]==self.registration,'REGISTRATION_CHANGED')
        return dict(phase=row[1],selected=row[2],observations=json.loads(row[3]),activation_allowed=False)

    def _move(self, was, phase, slot, observations):
        with closing(self._connect('rw')) as db, db:
            cur=db.execute('UPDATE trial SET phase=?,selected=?,observations=? WHERE id=1 AND registration=? AND phase=?', (phase,slot,encode(observations),self.registration,was))
            need(cur.rowcount==1, 'TRIAL_CONSUMED_OR_CHANGED')

    def exercise(self, probe):
        pins=json.loads(self.registration);seen=[]
        self._move('prepared','testing_candidate','candidate',seen)
        for slot in ('candidate','previous'):
            stage='testing_'+slot;pin=pins[slot]
            try:
                # A child must identify the launched image, record whether it became
                # ready, and observe OS exit. Timeouts / missing observations are unknown.
                v=probe(slot,dict(pin));need(type(v) is dict and set(v)=={'slot','version','sha256','started','exit_code','ready'} and v['started'] is True and v['slot']==slot and v['version']==pin['version'] and v['sha256']==pin['sha256'] and type(v['exit_code']) is int and 0<=v['exit_code']<=255 and type(v['ready']) is bool,'UNVERIFIED')
                ok=v['exit_code']==0 and v['ready'];failed=v['exit_code']>0 and not v['ready'];need(ok or failed,'AMBIGUOUS');seen.append(dict(v))
            except TargetScopeDeclined as exc:
                self._move(stage,'target_scope_changed',slot,seen+[exc.proof]);return self.inspect()
            except Exception:
                self._move(stage,'unknown',slot,seen);return self.inspect()
            if failed and slot=='candidate':
                self._move(stage,'testing_previous','previous',seen);continue
            phase=('candidate_ready' if slot=='candidate' else 'rolled_back') if ok else 'fallback_failed'
            self._move(stage,phase,slot,seen);return self.inspect()
