"""Assess trusted point-in-time observations of a pilot. Never issue a deploy/activation.
Inputs are supervisor readbacks, not assertions from an agent, client, or package.
"""
import math
import re

class Refused(ValueError): pass

def require(ok):
    if not ok: raise Refused('UPGRADE_UNCONFIRMED')

def shape(obj,fields): return type(obj) is dict and set(obj)==set(fields.split())
def integer(v): return type(v) is int and v>=0
def matches(v,pattern): return type(v) is str and re.fullmatch(pattern,v) is not None
def digest(v): return matches(v,'[0-9a-f]{64}')
def ident(v): return matches(v,'[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,127}')
def timestamp(v): return type(v) in (int,float) and 0<v<10**12 and math.isfinite(v)

def assess(manifest,readback,online=None):
    m,r=manifest,readback
    require(shape(m,'seat previous candidate memory turn'))
    s,t=m['seat'],m['turn'];require(shape(s,'tenant workspace employee instance host room computer profile') and digest(s['profile']) and all(ident(s[k]) for k in s if k!='profile'))
    old,new=m['previous'],m['candidate'];require(all(shape(v,'version sha256') and matches(v['version'],r'[0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,5}(?:-[a-z]{1,10}\.[0-9]{1,5})?') and digest(v['sha256']) for v in (old,new)) and old['version']!=new['version'] and old['sha256']!=new['sha256'])
    require(digest(m['memory']) and shape(t,'session message file bytes log') and matches(t['session'],'de-[a-f0-9]{24}') and ident(t['message']) and digest(t['file']) and digest(t['log']) and integer(t['bytes']) and 0<t['bytes']<=1048576)
    require(shape(r,'seat previous candidate memory_before memory_after turn source_unchanged replayed_turns old_exit candidate_start candidate_exit image') and r['seat']==s and r['previous']==old and r['candidate']==new and r['turn']==t and integer(r['turn']['bytes']))
    require(r['memory_before']==m['memory']==r['memory_after'] and r['source_unchanged'] is True and integer(r['replayed_turns']) and r['replayed_turns']==0)
    require(all(integer(r[k]) for k in ('old_exit','candidate_start','candidate_exit')) and 0<r['old_exit']<r['candidate_start']<r['candidate_exit'])
    def image(v):return type(v) is list and len(v)==2 and all(integer(n) for n in v) and v[1]>0
    require(image(r['image']));result=dict(status='candidate_data_verified',candidate=new.copy(),im_online=None,activation_allowed=False)
    if online is None:return result
    o=online;require(shape(o,'seat image candidate live_ns heartbeat_200 seen_before seen_after socket_verified origin reply member_quote sql_quote model_calls') and o['seat']==s and o['candidate']==new and image(o['image']) and o['image']==r['image'])
    require(integer(o['live_ns']) and o['live_ns']>r['candidate_exit'] and integer(o['heartbeat_200']) and o['heartbeat_200']>0 and timestamp(o['seen_after']) and timestamp(o['seen_before']) and o['seen_after']>o['seen_before'] and o['socket_verified'] is True)
    require(ident(o['origin']) and ident(o['reply']) and len({o['origin'],o['reply'],t['message']})==3 and o['member_quote']==o['sql_quote']==o['origin'] and integer(o['model_calls']) and o['model_calls']==1)
    return result|dict(status='candidate_online_observed',im_online=True)
