"""Build QA-only Linux node with two deterministic exit points. Never change the product source."""
from pathlib import Path
import os,json,subprocess
root=Path(__file__).resolve().parents[3]
node=root/'de-node';out=root/'dist/rc53';out.mkdir(exist_ok=True,parents=True)
source=node/'stage_history_linux.go';code=source.read_text()
for mark,point in [('pin, _ := json.Marshal(deploymentPin{t.Image, b.Generation, b.Merged})','before'),('r.Status = "paused"\n\t\t\t\t\t\tr.Code = ""\n\t\t\t\t\t\tr.Container = b.Merged','after')]:
    assert code.count(mark)==1
    code=code.replace(mark,'if os.Getenv("QA_SWITCH_EXIT")=="'+point+'" {os.Exit(83)}\n'+mark)
temp=out/'qa-stage.go';temp.write_text(code,encoding='utf-8')
overlay=out/'qa-stage.json';overlay.write_text(json.dumps({'Replace':{str(source):str(temp)}}))
subprocess.run(['go','build','-overlay',str(overlay),'-trimpath','-o',str(out/'qa-switch-exit'),'.'],cwd=node,env=dict(os.environ,GOOS='linux',GOARCH='amd64',CGO_ENABLED='0'),check=True)
