"""Point-in-time read only. An unavailable observer must never reuse a previous positive."""
import re
from ledger import Refused

def observe(view,computer,fetch):
    d=view['digest'];unknown={'release':d,'im_online':None}
    if view['deployment']!='installed_verified' or not isinstance(computer,str) or not re.fullmatch('[A-Za-z0-9_-]{1,128}',computer) or not fetch:return unknown
    try:r=fetch(d)
    except (Refused,OSError,ValueError):return unknown
    if type(r) is dict and set(r)=={'release','target','computer','worker','im_online'} and r['release']==d and r['target']==view['release']['target'] and r['computer']==computer and type(r['worker']) is str and re.fullmatch('[0-9a-f]{32}',r['worker']) and r['im_online'] is True:return r
    return unknown
