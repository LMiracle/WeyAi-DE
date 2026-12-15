"""Offline proof of one pinned, settled text turn. Not a general DSH log parser or resume authorization."""
from hashlib import sha256
import json
import re

class Refused(ValueError): pass

def need(ok,code):
    if not ok:raise Refused(code)

def unique(pairs):
    need(len(dict(pairs))==len(pairs),'DUPLICATE_KEY');return dict(pairs)

def digest(b):return sha256(b).hexdigest()

def text_hash(message):
    blocks=message.get('content');need(type(blocks) is list and len(blocks)==1 and type(blocks[0]) is dict and blocks[0].get('type')=='text' and isinstance(blocks[0].get('text'),str),'TEXT');return digest(blocks[0]['text'].encode())

def inspect(p,scope,profile,log,memory):
    hashes=('log_sha256','memory_sha256','profile_sha256','user_sha256','assistant_sha256')
    need(type(p) is dict and set(p)==set(hashes)|{'scope','format','session','message_id','generation'} and p['format']=='de-cold-text-evidence/1','PINS')
    need(type(scope) is dict and set(scope)=={'tenant','workspace','employee','room','instance'} and all(type(v) is str and re.fullmatch('[A-Za-z0-9][A-Za-z0-9_.-]{0,95}',v) for v in scope.values()) and scope==p['scope'],'SCOPE');need(all(type(p[k]) is str and re.fullmatch('[0-9a-f]{64}',p[k]) for k in hashes) and profile==p['profile_sha256'],'PINS')
    need(type(p['session']) is str and re.fullmatch('de-[a-f0-9]{24}',p['session']) and type(p['message_id']) is str and re.fullmatch('[A-Za-z0-9._:-]{1,160}',p['message_id']) and type(p['generation']) is int and p['generation']==4,'PINS')
    need(type(log) is bytes and 0<len(log)<=1048576 and log.endswith(b'\n') and digest(log)==p['log_sha256'],'LOG_PIN');need(type(memory) is bytes and len(memory)<=65536 and digest(memory)==p['memory_sha256'],'MEMORY_PIN')
    try:
        lines=log.split(b'\n')[:-1];need(0<len(lines)<=512 and all(0<len(x)<=262144 for x in lines),'LOG_LIMIT');head,*events=[json.loads(x.decode('utf8'),object_pairs_hook=unique) for x in lines];need(type(head) is dict and head.get('type')=='session' and head.get('version')==4 and head.get('id')==p['session'] and head.get('cwd')=='/work' and head.get('isSeeded') is False and head.get('parentSession') is None and head.get('origin') not in ('subagent','side'),'SESSION_HEADER');trace=[]
        for e in events:
            k=e['type'];d=e['data'];need(isinstance(k,str) and isinstance(d,dict) and not k.startswith(('tool/','tool-call/','job/','subagent/')),'NON_TEXT_SESSION')
            if k=='user/message' and d.get('source',{}).get('kind')=='user':need(d['id']==p['message_id'] and d['role']=='user' and text_hash(d)==p['user_sha256'],'USER');trace.append('user')
            if k=='assistant/message':need(d['turn']==1 and d['message']['role']=='assistant' and text_hash(d['message'])==p['assistant_sha256'],'ASSISTANT');trace.append('assistant')
            if k=='turn/start':need(d['turn']==1,'TURN');trace.append('start')
            if k=='turn/end':need(d['turn']==1 and d['reason']['kind']=='completed','TURN');trace.append('completed')
        need(trace==['start','user','assistant','completed'],'TURN_NOT_SETTLED')
    except Refused:raise
    except (KeyError,TypeError,AttributeError,UnicodeError,ValueError,RecursionError):raise Refused('LOG_FORMAT') from None
    return dict(format='de-cold-text-proof/1',settled_text_verified=True,resume_authorized=False,session=p['session'],message_id=p['message_id'],generation=4,log_sha256=p['log_sha256'],memory_sha256=p['memory_sha256'],user_sha256=p['user_sha256'],assistant_sha256=p['assistant_sha256'])
