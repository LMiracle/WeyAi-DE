"""Sales pilot: per-room decision state; no grant or delivery from unquoted text."""
import json
import re


def require(ok,code='UNVERIFIED_REPORT'):
    if not ok:
        raise ValueError(code)


class Desk:
    def __init__(self,db,tenant,employee,owner,owner_room,peer,peer_room):
        require(owner!=peer and employee not in (owner,peer) and owner_room!=peer_room,'ROLE_BINDING')
        self.db=db
        self.owner=owner
        self.roles={owner_room:owner,peer_room:peer}
        key=json.dumps([tenant,employee,owner,owner_room,peer,peer_room])
        with db:
            db.execute('CREATE TABLE IF NOT EXISTS pilot(k INTEGER PRIMARY KEY CHECK(k=1),binding TEXT)')
            db.execute('INSERT OR IGNORE INTO pilot VALUES(1,?)',(key,))
            require(db.execute('SELECT binding FROM pilot').fetchall()==[(key,)],'BINDING_CHANGED')
            db.execute('CREATE TABLE IF NOT EXISTS claims(id TEXT PRIMARY KEY)')
            db.execute('CREATE TABLE IF NOT EXISTS pending(origin TEXT PRIMARY KEY,ask TEXT UNIQUE,decision TEXT UNIQUE,reply TEXT)')

    def receive(self,room,user,mid,text,quote):
        if user is None or self.roles.get(room)!=user:
            return 'ignore'
        with self.db as db:
            if not db.execute('INSERT OR IGNORE INTO claims VALUES(?)',(mid,)).rowcount:
                return 'duplicate'
            if user!=self.owner:
                if not quote and re.search('本周|这周',text) and '净额' in text and not re.search('明细|区域|客户|订单|上周|下周',text):
                    return 'ask'
                return 'restricted'
            yes=re.fullmatch(r'(?:确认[，,：:]?)?(?:按退款日)?扣除(?:退款)?[。！! ]*',text.strip())
            if quote and yes:
                row=db.execute('UPDATE pending SET decision=? WHERE ask=? AND decision IS NULL RETURNING origin',(mid,quote)).fetchone()
                if row:return ('deliver',row[0])
            if quote or yes or (db.execute('SELECT 1 FROM pending WHERE decision IS NULL').fetchone() and '扣除' in text and '销售' not in text):
                return 'clarify'
            return 'talk'

    def asked(self,mid,qid):
        with self.db as db:
            db.execute('INSERT INTO pending(origin,ask) VALUES(?,?)',(mid,qid))

    def delivered(self,mid,rid):
        with self.db as db:
            require(db.execute('UPDATE pending SET reply=? WHERE origin=? AND decision IS NOT NULL AND reply IS NULL',(rid,mid)).rowcount==1,'DELIVERY_STATE')


def render(call,minimal=False):
    # Never trust generated amounts, disclose only fields allowed for the destination.
    require(call.get('is_error') is False and call.get('data_reads')=={'sales.csv':1,'refunds.csv':1})
    def amounts(row):
        require(type(row) is dict and set(row)=={'sales','refunds','net'} and all(type(n) is int for n in row.values()))
        require(row['sales']>=0 and row['refunds']>=0 and row['sales']-row['refunds']==row['net'])
        return '销售 {sales} 元，退款 {refunds} 元，净额 {net} 元'.format(**row)
    result=call.get('result')
    if call.get('view')=='total':
        total=amounts(result)
        return ('按退款日扣除，本周销售净额 {net} 元。'.format(**result) if minimal else '本周按退款日扣除：'+total+'。')
    require(not minimal and call.get('view')=='region' and type(result) is dict and set(result)=={'华东','华南'})
    return '本周按退款日扣除：\n'+'\n'.join(k+'：'+amounts(result[k])+'。' for k in ('华东','华南'))
