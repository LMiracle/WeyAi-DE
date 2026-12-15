"""Read-only Linux observations of five local-volume directories on the daemon host.

Not a lease/authorizer. The enrolling host supplies the exact resource bytes, full
protected path set, external exclusion record digest and daemon root; it owns writer
exclusion and namespace custody. Never point this at a client-side path mirror.
"""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import secrets
import stat
import sys
from threading import RLock
from store import Problem, canon, digest, need

ROLES=frozenset(('boot','signed','control','state','pair'))
CODE='DOCKER_BACKING_UNKNOWN'
CHANGE='DOCKER_BACKING_CHANGED'
OVERLAP='DOCKER_BACKING_OVERLAP'

def check(value,code=CODE):need(value,409,code)
def hx(s):return type(s) is str and re.fullmatch('[a-f0-9]{64}',s) is not None
def data(obj):return canon(obj).encode('utf8')
def checked_path(path):
    s=os.fspath(path)
    check(type(s) is str and s.startswith('/') and not s.startswith('//') and len(s)<=4096 and
          not any(ord(c)<32 for c in s) and all(x not in ('','.','..') for x in s[1:].split('/')))
    p=Path(s);check(len(p.parts)<=64);return p

def mount_id(fd):
    text=Path('/proc/self/fdinfo',str(fd)).read_text('ascii');m=re.findall(r'^mnt_id:\s*([1-9][0-9]*)$',text,re.M)
    check(len(m)==1);return int(m[0])

def inode_id(fd):
    s=os.fstat(fd);check(stat.S_ISDIR(s.st_mode) and s.st_ino>0)
    return (s.st_dev,s.st_ino,mount_id(fd))

def ns_identity():
    ns=os.stat('/proc/self/ns/mnt');boot=Path('/proc/sys/kernel/random/boot_id').read_text('ascii').strip()
    check(re.fullmatch('[a-f0-9-]{36}',boot) and ns.st_ino>0);return (boot,ns.st_dev,ns.st_ino)

@dataclass(frozen=True)
class HeldDir:
    fd:int
    identity:tuple

class BackingSample:
    def __init__(self,*,root,protected,resource_doc,pins,exclusions_sha256):
        self._dirs={};self._lock=RLock();self._pid=os.getpid();self._closed=False;self._lost=False
        try:
            check(sys.platform=='linux' and hasattr(os,'O_PATH') and hx(exclusions_sha256));self._flags=os.O_PATH|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC
            check(type(pins) is dict and set(pins)=={'engine_id','container_id','snapshot_sha256','resources_sha256'} and
                  all(hx(pins[k]) for k in ('container_id','snapshot_sha256','resources_sha256')) and
                  type(pins['engine_id']) is str and re.fullmatch('[A-Za-z0-9:_.-]{8,128}',pins['engine_id']))
            check(type(resource_doc) is bytes and 0<len(resource_doc)<=32768 and digest(resource_doc)==pins['resources_sha256']);r=json.loads(resource_doc)
            check(data(r)==resource_doc and r['format']=='de-docker-departure-resources/1' and r['engine_id']==pins['engine_id'] and r['worker']['id']==pins['container_id'] and set(r['volumes'])==ROLES)
            self._pins=dict(pins);self._exclusions=exclusions_sha256;self._ns=ns_identity();self._epoch=secrets.token_hex(32);self._root=checked_path(root);self._roles={}
            for role,v in r['volumes'].items():
                n=v['name'];check(type(n) is str and re.fullmatch('[A-Za-z0-9][A-Za-z0-9_.-]{1,127}',n) and v['driver']==v['scope']=='local')
                p=checked_path(v['source']);check(p==self._root/'volumes'/n/'_data');self._roles[role]=p
            check(len(set(self._roles.values()))==len(ROLES) and type(protected) in (list,tuple) and 0<len(protected)<=128)
            self._protected=tuple(checked_path(p) for p in protected);leaves=list(self._roles.values())+list(self._protected)
            for i,p in enumerate(leaves):
                for other in leaves[:i]:check(p!=other and p not in other.parents and other not in p.parents,OVERLAP)
                self._capture(p)
            # Cross-path aliases: retain every ancestor, compare physical IDs even if mount IDs differ.
            for i,p in enumerate(leaves):
                for other in leaves[:i]:
                    def lineage(path):return {self._dirs[x].identity[:2] for x in (path,*path.parents)}
                    check(self._dirs[p].identity[:2] not in lineage(other) and self._dirs[other].identity[:2] not in lineage(p),OVERLAP)
            # Plain local volumes only. Do not silently accept a separately mounted data directory.
            root_mount=self._dirs[self._root].identity[2]
            for p in self._roles.values():check(all(self._dirs[x].identity[2]==root_mount for x in (self._root/'volumes',p.parent,p)))
            self._role_pins={k:self._key(p) for k,p in self._roles.items()};self._protected_pins=sorted(self._key(p) for p in self._protected);self.observe()
        except Exception as exc:
            self.close()
            if isinstance(exc,Problem):raise
            raise Problem(409,CODE) from None

    def _capture(self,path):
        if path in self._dirs:return
        if path.parent==path:fd=os.open('/',self._flags)
        else:
            self._capture(path.parent);fd=os.open(path.name,self._flags,dir_fd=self._dirs[path.parent].fd)
        try:self._dirs[path]=HeldDir(fd,inode_id(fd))
        except BaseException:os.close(fd);raise

    def _key(self,path):
        ids=[self._dirs[x].identity for x in (*reversed(path.parents),path)]
        return digest(data(['de-backing-object/1',self._pins,self._epoch,self._ns,str(path),ids]))

    def _usable(self):check(not self._closed and not self._lost and self._pid==os.getpid() and self._ns==ns_identity())

    def frozen_backing(self):
        with self._lock:
            self._usable();return dict(self._role_pins),list(self._protected_pins)

    def observe(self,*,absent_roles=frozenset()):
        with self._lock:
            try:
                self._usable();check(type(absent_roles) in (set,frozenset) and absent_roles<=ROLES)
                absent={self._roles[k] for k in absent_roles};optional_parents={p.parent for p in absent}
                for p,held in self._dirs.items(): # ordered parents first; fresh component lookup relative to pinned parent
                    try:
                        fd=os.open('/',self._flags) if p.parent==p else os.open(p.name,self._flags,dir_fd=self._dirs[p.parent].fd)
                    except FileNotFoundError:
                        check((p in absent or p in optional_parents) and os.fstat(held.fd).st_nlink==0,CHANGE);continue
                    try:check(p not in absent and inode_id(fd)==held.identity and os.fstat(held.fd).st_nlink>0,CHANGE)
                    finally:os.close(fd)
                self._usable();return dict(backing={k:None if k in absent_roles else v for k,v in self._role_pins.items()},protected_backing=list(self._protected_pins))
            except Problem:
                self._lost=True
                raise
            except OSError:
                self._lost=True
                raise Problem(409,CHANGE) from None

    def resource_leaf(self):
        # Exclusions are NOT derived solely from these descriptors. The operator's
        # independent exclusion inventory/authority is a required separate input.
        self.observe();original=self.frozen_backing()
        return data(dict(format='de-docker-cleanup-fence/1',engine_id=self._pins['engine_id'],container_id=self._pins['container_id'],snapshot_sha256=self._pins['snapshot_sha256'],exclusions_sha256=self._exclusions,backing_sha256=digest(data(original))))

    def close(self):
        with self._lock:
            if self._closed:return
            self._closed=True
            for item in reversed(list(self._dirs.values())):os.close(item.fd)
            self._dirs.clear()
    def __enter__(self):self._usable();return self
    def __exit__(self,*_):self.close()
