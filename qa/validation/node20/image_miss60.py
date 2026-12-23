"""Shared Docker engine QA: simulate only the first destination lookup miss, not import or verification."""
from pathlib import Path
import json,subprocess,os
root=Path(__file__).resolve().parents[3];node=root/'de-node';out=root/'dist/rc6';out.mkdir(exist_ok=True,parents=True)
source=node/'tasks_linux.go';mark='r.Code = check()\n\t\t\tif r.Code == "TARGET_MISSING"'
text=source.read_text();assert text.count(mark)==1
probe=out/'miss.go';probe.write_text(text.replace(mark,'r.Code = "TARGET_MISSING"\n\t\t\tif r.Code == "TARGET_MISSING"'),encoding='utf-8')
overlay=out/'miss.json';overlay.write_text(json.dumps({'Replace':{str(source):str(probe)}}))
subprocess.run(['go','build','-overlay',str(overlay),'-trimpath','-o',str(out/'qa-miss'),'.'],cwd=node,env=dict(os.environ,GOOS='linux',GOARCH='amd64',CGO_ENABLED='0'),check=True)
