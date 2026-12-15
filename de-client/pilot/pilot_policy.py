"""Sales owner conversations remain free-form; only the exact decision reply can release a peer's answer."""
import re
import discussion

class Desk(discussion.Desk):
    def receive(self,room,user,mid,text,quote):
        if room in self.roles and self.roles[room]==user==self.owner and quote:
            pending=self.db.execute('SELECT 1 FROM pending WHERE ask=?',(quote,)).fetchone()
            decision=re.fullmatch(r'(?:确认[，,：:]?)?(?:按退款日)?扣除(?:退款)?[。！! ]*',text.strip())
            if not pending and not decision:
                # An ordinary quote is conversation context, never a consent token.
                quote=None
        return super().receive(room,user,mid,text,quote)

def accept_control(action,current,generation):
    if type(generation) is not int or generation!=current['generation']:
        return False
    state,version=current['state'],current['version']
    if state=='paused':return action=='resume'
    return state=='running' and (action=='pause' or
        (action=='upgrade' and version=='1.0.0') or
        (action=='rollback' and version=='1.0.1'))


def open_progress(db,binding):
    db.execute('PRAGMA trusted_schema=OFF')
    with db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='scope'").fetchone():
            if db.execute('SELECT 1 FROM sqlite_master').fetchone():raise ValueError('FOREIGN_STATE')
            db.execute('CREATE TABLE scope(k INTEGER PRIMARY KEY CHECK(k=1),binding TEXT NOT NULL)')
            db.execute('INSERT INTO scope VALUES(1,?)',(binding,))
            db.execute('CREATE TABLE trace(n INTEGER PRIMARY KEY,entry TEXT NOT NULL)')
            db.execute('CREATE TABLE origin_hash(mid TEXT PRIMARY KEY,original_sha TEXT)')
            db.execute('CREATE TABLE confirmed(mid TEXT PRIMARY KEY, question TEXT, rid TEXT UNIQUE, answer TEXT)')
        if db.execute('SELECT k,binding FROM scope').fetchall()!=[(1,binding)]:
            raise ValueError('WORKSPACE_BINDING')
        rows=db.execute('SELECT question,answer FROM confirmed ORDER BY rowid DESC LIMIT 4').fetchall()
    return [dict(user=q,assistant=a) for q,a in reversed(rows)]


def remember(db,mid,text,rid,answer):
    with db:db.execute('INSERT INTO confirmed VALUES(?,?,?,?)',(mid,text,rid,answer))

