"""Summarize a fixed observer's live read, not an authorization or a retained document."""
from ledger import canon,key,need
from local_trial_host import item,hex64,keys

def seal(reg,inventory,info,control_digest):
    def check(v):need(v,'RETAINED_SCOPE_UNCONFIRMED')
    try:
        check(reg['format']=='de-local-observer/2' and hex64(control_digest));check(keys(inventory,'decision target items') and inventory['decision']==reg['decision'] and inventory['target']==reg['target']);xs=inventory['items'];check(type(xs) is list and len(xs)==2 and all(item(x) for x in xs) and canon(xs[0])==canon(reg['baseline']) and all(xs[0][k]!=xs[1][k] for k in ('session','message','row','file','log')))
        check(keys(info,'profile memory items business_ids business_rows_sha256') and info['profile']==reg['profile'] and info['memory']==reg['memory'] and canon(info['items'])==canon(xs) and info['business_ids']==[x['row'] for x in xs]);check(type(reg['generation']) is int and reg['generation']>0);rows=info['business_rows_sha256'];check(type(rows) is list and len(rows)==len(xs) and all(hex64(x) for x in rows) and len(set(rows))==len(rows))
        return dict(format='de-retained-scope/1',registration_sha256=key(reg),scope_sha256=key([reg['decision'],reg['target'],reg['generation'],control_digest,info]),count=len(xs),activation_allowed=False)
    except (KeyError,TypeError,AttributeError):raise ValueError('RETAINED_SCOPE_UNCONFIRMED') from None
