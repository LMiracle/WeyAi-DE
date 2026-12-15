"""Offline Linux DSH technical candidate v1. Fixed regular-file copy; never runs bundle contents."""
import argparse
import hashlib
import json
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

EXE = 'deepseek-harness-sdk-runtime-linux-x64'
SO = 'immutable-native/node-addon-require-builtin-linux-x64-gnu/0.1.10/linux-x64-gnu/linux-x64-gnu-napi-v9.node'
SYSTEM = 'dfa6d5861f51ddb5112a7c92e560752d79c2a89362c0634c8d4f0fc888b21487'
ADDON = 'pkg/'+SYSTEM+'/@deepseek-ai/node-addon-system-linux-x64/bin/glibc/system.node'
PINS = {EXE:'ad35d8d764002adb6812cfb5e97aa55abf887ada0ea7ca9156ff1cbb2d1ed7a8', SO:'23048ee9bb5ee3bc20bce334b2fc7d3b5ad9c6b17028d0d40c2c54e199f0b826', ADDON:SYSTEM}
META = ('manifest.json','manifest.sig')
APPROVAL = '8618de931094eb42c11843bdc2aac1975e06674b43a38b6444a84051b0110c34'
LIMIT = 512*1024*1024

class Deny(Exception): pass

def need(value, code):
    if not value: raise Deny(code)

def parse(b):
    def unique(p):
        need(len(dict(p))==len(p),'FORMAT'); return dict(p)
    return json.loads(b.decode('utf8'), object_pairs_hook=unique)

def canon(v):
    return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()

def checked(raw, sig, trust, enrollment):
    need(len(sig)==64 and len(raw)<=16384 and trust.stat().st_size==44 and trust.read_bytes()[:12]==bytes.fromhex('302a300506032b6570032100'),'SIGNATURE')
    with tempfile.TemporaryDirectory() as tmp:
        msg=Path(tmp)/'message'; msg.write_bytes(raw); s=Path(tmp)/'sig'; s.write_bytes(sig)
        r=subprocess.run(['/usr/bin/openssl','pkeyutl','-verify','-rawin','-pubin','-keyform','DER','-inkey',str(trust.resolve()),'-in',str(msg),'-sigfile',str(s)],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=5)
        need(r.returncode==0,'SIGNATURE')
    m=parse(raw); need(canon(m)==raw and type(m) is dict and set(m)=={'format','target','files','config','config_revision','config_approval'} and m['format']=='de-linux-dsh-test/1','FORMAT')
    need(enrollment.stat().st_size<=4096,'BINDING'); t=parse(enrollment.read_bytes())
    need(type(t) is dict and set(t)=={'tenant','employee','host','instance','im'} and all(type(v) is str and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,95}',v) for v in t.values()) and t==m['target'] and t['host']==socket.gethostname(),'BINDING')
    cfg=m['config']; need(type(cfg) is dict and set(cfg)=={'employee','group','host','owner','rules','soul'} and type(m['config_revision']) is int and m['config_revision']==2,'CONFIG_APPROVAL')
    need(hashlib.sha256(canon([1,t['tenant'],t['employee'],2,cfg])).hexdigest()==m['config_approval']==APPROVAL and (cfg['host'],cfg['employee'])==(t['host'],t['employee']),'CONFIG_APPROVAL')
    need(m['files']==PINS,'PINS'); return m

def digest_stream(stream, output=None):
    h=hashlib.sha256(); size=0
    while True:
        b=stream.read(1024*1024)
        if not b: break
        size+=len(b); need(size<=LIMIT,'SIZE'); h.update(b)
        if output is not None: output.write(b)
    return h.hexdigest()

def install(pkg,trust,enrollment,seat):
    need(seat.is_dir() and not seat.is_symlink() and not any(seat.iterdir()),'SEAT_NOT_EMPTY')
    need(pkg.is_file() and not pkg.is_symlink() and pkg.stat().st_size<=LIMIT,'SIZE')
    stage=None
    try:
        with zipfile.ZipFile(pkg) as z:
            expected=set(PINS)|set(META); entries=z.infolist()
            need(len(entries)==len(expected) and set(z.namelist())==expected,'MEMBERS')
            for i in entries:
                need(i.orig_filename==i.filename and stat.S_IFMT(i.external_attr>>16) in (0,stat.S_IFREG) and i.compress_type==zipfile.ZIP_STORED and i.flag_bits&1==0 and i.file_size==i.compress_size and 0<i.file_size<=LIMIT,'MEMBERS')
            need(z.getinfo(META[0]).file_size<=16384 and z.getinfo(META[1]).file_size==64,'SIGNATURE')
            raw,sig=(z.read(n) for n in META); m=checked(raw,sig,trust,enrollment)
            stage=Path(tempfile.mkdtemp(dir=seat,prefix='.stage-'))
            for name,wanted in PINS.items():
                target=stage/name; target.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
                with z.open(name) as source, target.open('xb') as dest: need(digest_stream(source,dest)==wanted,'PAYLOAD')
                target.chmod(0o555 if name==EXE else 0o444)
            for name,data in zip(META,(raw,sig)):
                f=stage/name; f.write_bytes(data); f.chmod(0o444)
        stage.rename(seat/'active'); stage=None
        return dict(installed=sorted(PINS),manifest_sha256=hashlib.sha256(raw).hexdigest(),target=m['target'])
    finally:
        if stage is not None: shutil.rmtree(stage)

def verify(trust,enrollment,seat):
    active=seat/'active'; need(active.is_dir() and not active.is_symlink(),'INACTIVE')
    leaves=set(); dirs=set()
    for f in active.rglob('*'):
        need(not f.is_symlink(),'MEMBERS'); rel=f.relative_to(active).as_posix()
        if f.is_dir(): dirs.add(rel)
        else: need(f.is_file(),'MEMBERS'); leaves.add(rel)
    need(leaves==set(PINS)|set(META) and dirs=={d.as_posix() for n in PINS for d in Path(n).parents if str(d)!='.'},'MEMBERS')
    need((active/META[0]).stat().st_size<=16384 and (active/META[1]).stat().st_size==64,'SIGNATURE')
    raw=(active/META[0]).read_bytes(); m=checked(raw,(active/META[1]).read_bytes(),trust,enrollment)
    for name,wanted in PINS.items():
        with (active/name).open('rb') as f: need(digest_stream(f)==wanted,'PAYLOAD')
    return dict(target=m['target'],files=m['files'],manifest_sha256=hashlib.sha256(raw).hexdigest(),config_approval=m['config_approval'])

if __name__=='__main__':
    os.umask(0o077); p=argparse.ArgumentParser(description=__doc__); subs=p.add_subparsers(dest='op'); sub=subs.add_parser('install'); sub.add_argument('package',type=Path); check=subs.add_parser('verify')
    for q in (sub,check):
        for field in ('trust','enrollment','seat'): q.add_argument(field,type=Path)
    a=p.parse_args()
    try:
        if a.op=='install': result=install(a.package,a.trust,a.enrollment,a.seat)
        elif a.op=='verify': result=verify(a.trust,a.enrollment,a.seat)
        else: p.error('install or verify required')
        print(json.dumps(result,sort_keys=True)); sys.exit(0)
    except (Deny,OSError,ValueError,KeyError,TypeError,RuntimeError,RecursionError,zipfile.BadZipFile,subprocess.SubprocessError) as e:
        print(json.dumps({'error':str(e) if isinstance(e,Deny) else 'INVALID_INPUT'})); sys.exit(2)
