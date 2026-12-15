"""Fixed live readback: no writable database, callbacks, receipt files chosen by clients, or activation."""
from pathlib import Path
import json
import local_trial_host as h

def inspect_resources(host):
    root=host.root;r=host.r;t=r['target'];generation=r['generation'];desired={k:t[k] for k in ('tenant','employee','host','instance')}|dict(im=r['room'])
    def control():
        a=h.sql(root/'authority/anchor.sqlite','SELECT target,gen,retired FROM authority WHERE tenant=? AND employee=?',(t['tenant'],t['employee']));s=h.sql(root/'seat/anchor.sqlite','SELECT enrollment,generation,sequence,retired,digest,pair FROM seat WHERE id=1');h.check(len(a)==len(s)==1 and json.loads(a[0][0])==desired and a[0][1:]==(generation,1));enroll,gen,seq,retired,digest,pair=s[0];enroll=json.loads(enroll);pair=json.loads(pair);h.check(enroll['target']==desired and gen==retired==generation);lease=h.lifecycle.verified(pair['lease'],enroll['keys']['lease'],h.lifecycle.lease);release=h.lifecycle.verified(pair['release'],enroll['keys']['release'],h.lifecycle.release);h.check(lease['target']==release['target']==desired and lease['generation']==release['generation']==generation and seq==release['sequence'] and h.lifecycle.sha(h.lifecycle.json_bytes(release))==digest);return h.key([list(a[0][1:]),enroll,gen,seq,retired,digest,pair])
    old=control();data=h.admin_json(root/'retained.json');h.check(h.keys(data,'decision target items') and data['decision']==r['decision'] and data['target']==t and type(data['items']) is list and len(data['items'])==2 and all(h.item(x) for x in data['items']) and h.canon(data['items'][0])==h.canon(r['baseline']));cmd=host.sandbox()+['--ro-bind',str(root/'signed-backup'),'/profile','--ro-bind',str(root/'frozen'),'/snapshot','--ro-bind',str(root/'business'),'/business','--tmpfs','/tmp'];
    for p in ('signed-backup','frozen','business'):h.protected(root/p)
    for n in ('local_trial_child.py','tenant_profile_receiver.py'):cmd+=['--ro-bind',host.helper(n),'/svc/'+n]
    info=host.invoke(cmd+host.drop()+['/svc/local_trial_child.py'],dict(registration=r,items=data['items']));h.check(h.canon(info['items'])==h.canon(data['items']) and old==control() and h.key(h.admin_json(root/'registration.json'))==host.pin and h.canon(h.admin_json(root/'retained.json'))==h.canon(data))
    return data,info,old

def scope_seal(host):
    from retained_scope import seal
    data,info,authority=inspect_resources(host)
    return seal(host.r,data,info,authority)

def observe(host):
    r=host.r;data,info,_=inspect_resources(host)
    # The stricter approval seal uses full row digests. Keep the rollback witness ABI unchanged.
    info={k:info[k] for k in ('profile','memory','items','business_ids')}
    w=dict(decision=r['decision'],target=r['target'],read_by=r['programs']['previous'],check='REVOKED',authority_retired=1,seat_retired=1,new_model_calls=0,**info)
    return dict(items=data['items'],witness=w)
