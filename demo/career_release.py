"""Additional, explicitly approved real-model layer, beside the unchanged base installation."""
import json, os, stat
from pathlib import Path
import delivery as d
LAYER=Path('/opt/weyai-de/live-chat'); APP=Path('/var/lib/weyai-de/live-approved.json'); NAMES=('live_employee.py','live_worker.py')

SOURCES={'live_employee.py':'career_employee.py','live_worker.py':'live_worker.py'}

def compose(base,files):
    d._need(d.SHA.fullmatch(base) and set(files)==set(NAMES) and all(d.SHA.fullmatch(h) for h in files.values()),'LIVE_INPUTS')
    return dict(schema=1,owner='A-backup',employee='A-sales',org='A',model='gpt-6.2-sol',grant='career-private-dm-v1',base=base,files=files)

def inputs(base):return compose(base,{name:d._sha(d._read(d.HERE/SOURCES[name])) for name in NAMES})

def approve(base,seen):
    d._scope();manifest=inputs(base);raw=d._canon(manifest);d._need(d._sha(raw)==seen,'LIVE_STALE_REVIEW');d._put(APP,raw)
    d._need(d._read(APP)==raw,'LIVE_APPROVAL_READBACK')

def install(slot,base):
    d._scope();d.check(slot,base);raw=d._read(APP);manifest=inputs(base);d._need(raw==d._canon(manifest),'LIVE_NOT_APPROVED');LAYER.mkdir(mode=0o700)
    for name in NAMES:
        b=d._read(d.HERE/SOURCES[name]);d._need(d._sha(b)==manifest['files'][name],'LIVE_SOURCE_CHANGED');d._put(LAYER/name,b)
    d._put(LAYER/'manifest.json',raw);LAYER.chmod(0o555);return verify_live(slot,base)

def verify_live(slot,base):
    d._scope();d._need(slot==d.SLOT and d._directory(LAYER) and stat.S_IMODE(LAYER.stat().st_mode)==0o555 and {p.name for p in LAYER.iterdir()}==set(NAMES)|{'manifest.json'},'LIVE_TREE')
    raw=d._read(APP);m=json.loads(raw);d._need(raw==d._read(LAYER/'manifest.json')==d._canon(compose(base,m['files'])),'LIVE_APPROVAL')
    for p in (APP,*LAYER.iterdir()):
        s=p.lstat();d._need(s.st_uid==0 and stat.S_IMODE(s.st_mode)==0o444,'LIVE_PERMISSIONS')
    for name in NAMES:d._need(d._sha(d._read(LAYER/name))==m['files'][name],'LIVE_INTEGRITY')
    return dict(release=d._sha(raw),base=base,layer=LAYER,entry_sha256=m['files']['live_employee.py'],model=m['model'])