"""One operator-approved presentation. No model call at startup, refresh, or shutdown."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
import webbrowser

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import live
import live_web
import live_provider as model
from presentation_gateway import Presentation,ManualWeb

HOME=live.ROOT/'qa/evidence/presentation-20261211-a'

def candidate():
    return {**live.identity(),**{p:live.sha((HERE/p).read_bytes()) for p in ('presentation.py','presentation_gateway.py','presentation_smoke.mjs')}}

def local_response(path,key,wire,deadline,cancelled):
    # Explicit offline transport: NO external sockets, credentials, or real provider fallback.
    body=json.loads(wire);msg={'role':'assistant','content':'离线演示验证：本回复只用于无外发联验。'};stop='stop'
    if body.get('tools'):
        view=body['tools'][0]['function']['parameters']['properties']['view']['enum'][0]
        msg={'role':'assistant','content':None,'tool_calls':[model._call('fixture_call',view)]};stop='tool_calls'
    return json.dumps({'model':model._PIN,'choices':[{'index':0,'message':msg,'finish_reason':stop}]}).encode()

def main():
    ap=argparse.ArgumentParser();ap.add_argument('mode',choices=['rehearse','present','stop']);ap.add_argument('--open',action='store_true');args=ap.parse_args()
    live.need(os.name=='nt' and __debug__,'WINDOWS_REQUIRED');HOME.mkdir(parents=True,exist_ok=True);lease=HOME/'current.json';verified=HOME/'rehearsed.json'
    if args.mode=='stop':
        if not lease.exists():print('No active presentation.');return
        live.exclusive(HOME/('stop-'+json.loads(lease.read_bytes())['id']),{});print('Presentation stop requested.');return
    offline=args.mode=='rehearse';files=candidate();run=secrets.token_hex(8);out=HOME/run;out.mkdir();live.exclusive(out/'candidate.json',files)
    if not offline:
        live.need(verified.is_file() and json.loads(verified.read_bytes())['candidate']==files,'OFFLINE_REHEARSAL_REQUIRED')
        model._config(live.ROOT) # Validate only: no network. Never log settings.
        live.need(not (HOME/'claimed.json').exists(),'THIS_PRESENTATION_ALREADY_CLAIMED')
    # Cookies ignore TCP port; use a distinct name in this standalone Python process.
    live_web.COOKIE='weyai_presentation_'+('rehearsal' if offline else 'member');port=18466 if offline else 18465
    with ExitStack() as stack:
        if offline:
            from unittest.mock import patch
            stack.enter_context(patch.object(model,'_config',return_value=('/offline','not-a-real-key')))
            stack.enter_context(patch.object(model,'_post',side_effect=local_response))
        g=Presentation(live.ROOT,out/'requests.sqlite');seat,pump=stack.enter_context(live.running(g,files))
        url=stack.enter_context(live_web.web(ManualWeb(seat,g),port=port))
        if not offline:
            # Claim the human session before exposing paid inference. The pump has no manual grant at boot.
            live.exclusive(HOME/'claimed.json',{'id':run,'policy':'manual-approved-synthetic-only','seat_limit':'2h'})
        subprocess.run(['node',str(HERE/'presentation_smoke.mjs'),'offline' if offline else 'readonly',str(out)],check=True,timeout=360)
        audit=live.call(seat,op='audit');worker=audit['worker'];visible=json.loads((out/'browser.json').read_bytes());bind=audit['binding'];n=g.attempts()
        live.need(visible['pass'] and worker['online'] and bind['heartbeat'] and bind['employee']=='A-sales' and visible['member']=='A-backup','READINESS')
        if offline:
            pairs={(r['id'],r['quote']) for r in audit['rows'] if r['author']=='A-sales'}
            live.need(n==6 and all(e['stage']=='accepted' for e in pump.events) and len(pump.events)==6 and worker['turns']==4 and not worker['failures'] and worker['tool_calls']==2 and len(pairs)==4 and all((r['reply'],r['id']) in pairs for r in visible['pairs']),'REHEARSAL_CHAIN')
            live.exclusive(out/'pass.json',dict(attempts=n,native_turns=4,quoted_pairs=len(pairs),tools=2,external=0))
            live.exclusive(out/'rehearsed.json',{'candidate':files,'run':run});os.replace(out/'rehearsed.json',verified);print('REHEARSAL PASS: 4 native turns; 6 offline attempts; 0 external requests',flush=True);return
        live.need(not audit['rows'] and n==0 and not pump.events,'REAL_START_MUST_BE_IDLE')
        live.exclusive(out/'ready.json',dict(port=port,model=model._PIN,member=visible['member'],employee=visible['employee'],heartbeat=bind['heartbeat'],at_start=n,local_session_budget=None,automatic_retry=False))
        live.exclusive(lease,{'id':run});print('PRESENTATION READY',url,'manual sends only; no local count ceiling',flush=True)
        try:
            if args.open:webbrowser.open(url)
            while not (HOME/('stop-'+run)).exists() and seat.proc.poll() is None and not pump.error:time.sleep(.5)
        except KeyboardInterrupt:pass
        finally:
            if lease.is_file() and json.loads(lease.read_bytes())['id']==run:lease.unlink()
            live.exclusive(out/'closed.json',dict(attempts=g.attempts()));print('PRESENTATION CLOSED',flush=True)

if __name__=='__main__':
    try:main()
    except Exception as exc:
        import re
        reason=str(exc);print('PRESENTATION STOPPED:',reason if re.fullmatch('[A-Z_]{1,70}',reason) else type(exc).__name__,flush=True);sys.exit(2)
