"""Session-scoped manual presentation grant. The ordinary four-call ledger is never opened."""
from contextlib import closing
import hashlib
import re
import sqlite3
import threading

import live_provider as model


def require(value, code):
    if not value:
        raise model.ProviderError(code)


class Presentation:
    def __init__(self, root, ledger):
        self.root, self.ledger = root, ledger
        self.lock = threading.RLock()
        self.origin = self.text = self.pending = None
        with closing(sqlite3.connect(ledger)) as db, db:
            db.execute('CREATE TABLE IF NOT EXISTS turns(origin TEXT PRIMARY KEY NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS attempts(origin TEXT NOT NULL, step INTEGER NOT NULL, PRIMARY KEY(origin,step))')

    def attempts(self):
        with closing(sqlite3.connect(self.ledger)) as db:
            return db.execute('SELECT COUNT(*) FROM attempts').fetchone()[0]

    @staticmethod
    def _digest(mid):
        return hashlib.sha256(mid.encode('ascii')).hexdigest()

    def accept(self, mid, text):
        require(type(mid) is str and re.fullmatch(r'm-[\w-]{1,124}',mid,re.ASCII) and model.Provider.approve_text(text),'PRESENTATION_SCOPE')
        with self.lock, closing(sqlite3.connect(self.ledger)) as db, db:
            try:
                db.execute('INSERT INTO turns VALUES (?)',(self._digest(mid),))
            except sqlite3.IntegrityError:
                raise model.ProviderError('PRESENTATION_REPLAY') from None
            self.origin,self.text,self.pending = mid,text,None

    def complete(self, body):
        step,view,call_id,wire = model._project(body)
        with self.lock:
            mid = self.origin
            require(mid and step == model._STEPS[self.text][0] + int(call_id is not None) and
                    (call_id is None or self.pending == call_id),'PRESENTATION_NO_GRANT')
            path,key = model._config(self.root)
            with closing(sqlite3.connect(self.ledger)) as db, db:
                try:
                    db.execute('INSERT INTO attempts VALUES (?,?)',(self._digest(mid),step))
                except sqlite3.IntegrityError:
                    raise model.ProviderError('PRESENTATION_REPLAY') from None
            self.pending = None
        # Committed before any network operation. No retry, fallback or shared take-all API.
        result = model._once(path,key,wire,view if call_id is None else None)
        if view is not None and call_id is None:
            with self.lock:
                require(self.origin == mid,'PRESENTATION_STALE')
                self.pending = result['choices'][0]['message']['tool_calls'][0]['id']
        return result


class ManualWeb:
    """Only an accepted native member send may mint a turn; a refresh/WS receipt cannot."""
    def __init__(self, seat, provider):
        self.seat,self.provider = seat,provider

    @staticmethod
    def denied(status,code):
        return {'ok':True,'data':{'status':status,'body':{'error':code}}}

    def call(self, msg):
        writes = msg.get('op')=='native_web' and msg.get('action')=='rest' and msg.get('method')=='POST' and re.fullmatch(r'/api/conversations/[\w-]+/messages',msg.get('target',''),re.ASCII)
        if not writes:
            return self.seat.call(msg)
        body=msg.get('body'); text=body.get('body') if isinstance(body,dict) else None
        if not model.Provider.approve_text(text):
            return self.denied(422,'PRESENTATION_APPROVED_QUESTIONS_ONLY')
        # Serialize registration with the model pump: an accepted question can reach DSH before HTTP returns.
        with self.provider.lock:
            if self.provider.origin:
                audit=self.seat.call({'op':'audit'})
                if not audit.get('ok') or not any(r['author']=='A-sales' and r['quote']==self.provider.origin for r in audit['data']['rows']):
                    return self.denied(409,'PRESENTATION_WAIT_FOR_EMPLOYEE')
            response=self.seat.call(msg)
            if response.get('ok') and response['data'].get('status')==202:
                mid=response['data']['body'].get('id')
                try:self.provider.accept(mid,text)
                except model.ProviderError:return self.denied(409,'PRESENTATION_REPLAY')
            return response
