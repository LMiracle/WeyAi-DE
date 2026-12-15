"""Operator-only single-group attachment. Sealing is not activation or a send grant."""
import re,time
from store import canon,digest,ident,need
from group_control import binding,installed_binding
from group_routing import GroupRouting

class RouteRelease:
    def __init__(self,delivery):self.d=delivery
    def seal(self,actor,org,emp,expected,approval):
        d=self.d;b=binding(expected)
        with d.store.tx(True) as db:
            d.store.scope(db,actor,org,True);need(type(approval) is dict and set(approval)=={'group','route_revision','route_digest','expires'},400,'INVALID_ROUTE_APPROVAL')
            group=ident(approval['group']);rev=approval['route_revision'];pin=approval['route_digest'];expires=approval['expires'];now=int(time.time())
            need(type(rev) is int and 0<rev<2**53 and type(pin) is str and re.fullmatch('[a-f0-9]{64}',pin) and type(expires) is int and now<expires<=now+3600,409,'ROUTE_APPROVAL_INVALID')
            # The assignment generation comes from the operator's independent placement record,
            # never from the downloaded policy. The rest must match verified control state.
            original=installed_binding(d,db,actor,org,emp,b['digest'],b['revision'],group)
            need(all(b[k]==v for k,v in original.items()),409,'ROUTE_DEPLOYMENT_CHANGED')
            t=d.store.scope(db,actor,org,True);r=GroupRouting._latest(db,(org,group));need(r and r['rev']==rev and r['sha']==pin,409,'ROUTING_CHANGED');p=GroupRouting._check(r,t,group);GroupRouting._eligible(p,GroupRouting._roster(db,org,group));need(emp in {e['id'] for e in p['employees']},409,'EMPLOYEE_NOT_ROUTED')
            body=dict(format='de-employee-group-route/1',binding=b,approval=dict(approval),issued=now,route=r['body']);raw=canon(body).encode();need(len(raw)<=180000,400,'ROUTE_TOO_LARGE');sig=d._sign(org,'sign',raw);need(sig.get('public')==b['public'] and re.fullmatch('[a-f0-9]{128}',sig.get('signature','')),409,'SIGNER_CHANGED')
            envelope=dict(body=body,signature=sig['signature']);db.execute('CREATE TABLE IF NOT EXISTS route_issues(envelope_sha TEXT PRIMARY KEY,org TEXT NOT NULL,employee TEXT NOT NULL,room TEXT NOT NULL,profile_sha TEXT NOT NULL,route_rev INTEGER NOT NULL,route_sha TEXT NOT NULL,actor TEXT NOT NULL,issued INTEGER NOT NULL,expires INTEGER NOT NULL)');db.execute('INSERT OR IGNORE INTO route_issues VALUES(?,?,?,?,?,?,?,?,?,?)',(digest(canon(envelope).encode()),org,emp,group,b['digest'],rev,pin,actor,now,expires));return envelope
