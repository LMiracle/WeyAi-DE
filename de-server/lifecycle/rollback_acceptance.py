"""Fail-closed summary of already verified host observations, never an activation or restore command.
The caller owns both the pre-switch registration and the independent current readbacks.
"""
import re

class Refused(ValueError):pass

def need(v):
    if not v:raise Refused('ROLLBACK_NOT_VERIFIED')

def ident(s):return type(s) is str and re.fullmatch('[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}',s)
def digest(s):return type(s) is str and re.fullmatch('[0-9a-f]{64}',s)
def keys(d,names):return type(d) is dict and set(d)==set(names.split())

def assess(manifest,items,selector,witness):
    try:
        m=manifest;w=witness;need(keys(m,'decision target programs profile memory') and ident(m['decision']) and keys(m['target'],'employee host instance tenant workspace') and all(ident(x) for x in m['target'].values()));need(all(digest(m[k]) for k in ('profile','memory')) and keys(m['programs'],'candidate previous'))
        pins=m['programs'];need(all(keys(v,'version sha256') and ident(v['version']) and digest(v['sha256']) for v in pins.values()) and all(pins['candidate'][k]!=pins['previous'][k] for k in ('sha256','version')))
        need(keys(selector,'phase selected activation_allowed observations') and selector['phase']=='rolled_back' and selector['selected']=='previous' and selector['activation_allowed'] is False);obs=selector['observations'];need(type(obs) is list and len(obs)==2)
        for k,o in zip(('candidate','previous'),obs):
            need(keys(o,'slot version sha256 started ready exit_code') and o['slot']==k and o['started'] is True and type(o['exit_code']) is int and {s:o[s] for s in ('version','sha256')}==pins[k]);need((o['ready'] is False and 1<=o['exit_code']<=255) if k=='candidate' else (o['ready'] is True and o['exit_code']==0))
        need(type(items) is list and len(items)==2)
        for t in items:need(keys(t,'session message log file bytes row') and re.fullmatch('de-[a-f0-9]{24}',t['session']) and all(ident(t[x]) for x in ('message','row')) and all(digest(t[x]) for x in ('file','log')) and type(t['bytes']) is int and 0<t['bytes']<=1048576)
        need(all(items[0][k]!=items[1][k] for k in ('session','message','log','file','row')));need(keys(w,'decision target profile memory items read_by business_ids check authority_retired seat_retired new_model_calls') and all(w[k]==m[k] for k in ('decision','target','profile','memory')) and w['read_by']==pins['previous'] and w['items']==items and all(type(t['bytes']) is int for t in w['items']));need(w['business_ids']==[x['row'] for x in items] and w['check']=='REVOKED' and all(type(w[k]) is int and w[k]==1 for k in ('authority_retired','seat_retired')) and type(w['new_model_calls']) is int and w['new_model_calls']==0)
        return dict(status='verified_offline_rollback',decision=m['decision'],retained=len(items),activation_allowed=False)
    except (TypeError,KeyError,AttributeError):raise Refused('ROLLBACK_NOT_VERIFIED') from None
