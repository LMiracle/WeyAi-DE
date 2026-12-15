"""Windows browser: act in the unmodified DE-Server console; no API writes."""
from contextlib import contextmanager
from pathlib import Path
import json
import re
import subprocess
import shutil
from threading import Event, Thread


def need(ok, code):
    if not ok:
        raise ValueError(code)


@contextmanager
def serve(store, actor, delivery):
    from web import make_server
    server, grant = make_server(store, actor, 0, delivery=delivery)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f'http://127.0.0.1:{server.server_port}', grant
    finally:
        server.shutdown()
        thread.join(6)
        server.server_close()


def install(store, actor, org, employee, profile, delivery, scratch, proof):
    node=shutil.which('node')
    need(node and Path('C:/Program Files/Google/Chrome/Application/chrome.exe').is_file(),'WINDOWS_CHROME_NODE_REQUIRED')
    scratch.mkdir()
    stop=Event()
    approved=[]
    def approve():
        try:
            while not stop.wait(.1):
                try:
                    pin=json.loads((scratch/'frozen.json').read_bytes())['digest']
                except (FileNotFoundError,ValueError):
                    continue
                need(re.fullmatch('[a-f0-9]{64}',pin),'FROZEN_DIGEST')
                cfg=json.loads(store.candidate(actor,org,employee,pin))
                need(cfg['profile']==profile and cfg['revision']==1 and cfg['workspace']=='A' and
                     delivery.status(actor,org,employee)==dict(state='not_authorized',observed=None),'FROZEN_CONTROL_BINDING')
                approval=delivery.authorize(actor,org,employee,pin)
                proof['approval']=approval
                approved.append(approval)
                with (scratch/'approval.json').open('x',encoding='utf-8') as out:
                    json.dump(dict(digest=pin),out)
                return
        except Exception as exc:
            code=getattr(exc,'code',str(exc))
            proof['operator_error']=code if re.fullmatch(r'[A-Z_0-9]{2,70}',code) else type(exc).__name__
    with serve(store,actor,delivery) as (origin,grant):
        op=Thread(target=approve,daemon=True)
        op.start()
        try:
            p=subprocess.run([node,str(Path(__file__).with_name('windows_browser.mjs'))],
                input=json.dumps(dict(origin=origin,grant=grant,temp=str(scratch),actor=actor,org=org,emp=employee,
                                      workspace='A',profile=profile)).encode(),capture_output=True,timeout=110)
            proof['browser_exit']=p.returncode
            need(0<len(p.stdout)<12000,'WINDOWS_BROWSER_OUTPUT')
            proof.update(json.loads(p.stdout))
            need(p.returncode==0 and proof.get('stage')=='installed' and proof.get('profile_removed') is True,
                 proof.get('error','WINDOWS_CONSOLE_FAILURE'))
            need(len(approved)==1 and proof['digest']==approved[0]['authorized'],'APPROVED_BROWSER_DIGEST')
            readback=delivery.status(actor,org,employee)
            need(readback['state']=='config_installed','CONTROL_SQL_INSTALL')
            proof['installed']=readback['observed']
            return approved[0],readback['observed']
        finally:
            stop.set()
            op.join(28)
            need(not op.is_alive(),'OPERATOR_THREAD_STOP')
