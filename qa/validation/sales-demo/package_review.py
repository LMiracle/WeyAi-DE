"""Package only the local sales demo overlay and recorded synthetic review material."""
import base64, hashlib, html, json, sys, zipfile
from pathlib import Path
root=Path(__file__).resolve().parents[3]
e=root/'qa/evidence'/sys.argv[1]; assert e.resolve().parent==root/'qa/evidence'
r=json.loads((e/'receipt.json').read_bytes()); win=json.loads((e/'windows-launch.json').read_bytes())
assert r['status']=='PASS' and r['cleanup_verified'] and win['exits']==[0,0] and win['port_released']
assert r['state']['mode']=='scripted-loopback' and r['checks']['sql_matches_views'] and len(r['checks']['tool_to_committed_reply'])==2
s=r['source_snapshot']; w=win['cmd_sha256']; sha=lambda b:hashlib.sha256(b).hexdigest()
files=[root/'demo'/n for n in ('README.md','start.cmd','stop.cmd','windows-python.cmd','launch.py','bootstrap.py','seat.py','delivery.py','delivery_contract.md','employee.py','worker_host.py','console.html','acceptance.py','browser-driver.mjs','test_browser_run.py','test_employee.py','test_delivery.py','test_operator_gateway.py','test_console.mjs')]
for p in files:
    if p.suffix!='.md':assert sha(p.read_bytes())==(w if p.suffix=='.cmd' else s)[p.name],p.name
shots=[('D1-installed.png','1 · 发布并上线','管理页将 A-peer 保存为负责人，批准和实际安装的发布摘要相同。'),('D2-weekly.png','2 · 负责人查周报','员工读取演示周的两张合成表，在原私聊汇报销售、退款和净额。'),('D3-confirmed.png','3 · 确认后回复提问人','员工只向配置的负责人询问退款口径，确认后引用同事的原问题回复。')]
parts=[]
for n,title,caption in shots:
    b=(e/n).read_bytes();assert b.startswith(b'\x89PNG\r\n\x1a\n');parts.append(f'<section><h2>{title}</h2><p>{caption}</p><img alt="{title} 实测截图" src="data:image/png;base64,{base64.b64encode(b).decode()}"></section>')
page=e/'展示回顾.html'
page.write_text('''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>销售数字员工 · 实测回顾</title><style>*{box-sizing:border-box}body{font:16px/1.6 system-ui,sans-serif;color:#14263d;background:#f2f5f9;max-width:1020px;padding:clamp(12px,3vw,32px);margin:auto}header,section{background:white;padding:clamp(16px,3vw,32px);margin-bottom:18px;border-radius:12px}header{background:#193653;color:white}h1,h2,p{margin:0 0 .6em}img{display:block;max-width:100%;height:auto;border:1px solid #dde3e8}small{color:#d2e7fc}</style><header><small>WeyAi-DE / 本机离线演示版 v0.1</small><h1>销售数字员工 · 验收回顾</h1><p>这是同一轮真实浏览器截图，不是正在运行的服务。双击工作区 demo/start.cmd 可自己操作。</p><p>真实 Cumora、DSH、周报工具；脚本模型。原表复算为销售 {sales} 元、退款 {refunds} 元、净额 {net} 元。</p></header>'''.replace('{sales}',str(r['checks']['oracle']['sales'])).replace('{refunds}',str(r['checks']['oracle']['refunds'])).replace('{net}',str(r['checks']['oracle']['net']))+''.join(parts)+'</html>',encoding='utf8')
files.extend([e/n for n in ('browser.json','receipt.json','windows-launch.json',*(x[0] for x in shots),page.name)])
out=root/'dist'/'WeyAi-DE-sales-demo-v0.1-workspace.zip';out.parent.mkdir(exist_ok=True)
with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as z:
    for p in files:z.write(p,p.relative_to(root).as_posix())
    z.writestr('VERSION.txt','Sales demo v0.1 / workspace overlay. Requires original WeyAi-DE workspace, local frozen packages and prepared WSL Ubuntu. Not a standalone customer installer. Start: demo/start.cmd; stop: demo/stop.cmd.\n')
with zipfile.ZipFile(out) as z:
    assert z.testzip() is None and len(z.namelist())==len(files)+1
    assert all(sha(z.read(p.relative_to(root).as_posix()))==sha(p.read_bytes()) for p in files)
print(out, out.stat().st_size,sha(out.read_bytes()),'entries',len(files)+1);print(page)
