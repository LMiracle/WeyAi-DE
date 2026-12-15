"""Connect one Cumora test conversation to one real Linux DSH turn. No manual message replay."""
import json, os, queue, re, runpy, secrets, subprocess, sys, threading, time
from pathlib import Path
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
turn=runpy.run_path(str(HERE/'dsh_turn.py'))

def main():
    bridge=ROOT/'qa/spikes/t03-im-bridge/bridge.py'
    if not bridge.is_file():raise ValueError('IM_DRIVER_NOT_AVAILABLE')
    nonce=secrets.token_hex(8);prompt='Reply with only DE-'+nonce+'.'
    env={k:os.environ[k] for k in ('PATH','SYSTEMROOT','WINDIR','LOCALAPPDATA','USERPROFILE','TEMP','TMP','APPDATA','COMSPEC','PROGRAMDATA') if k in os.environ}
    proc=subprocess.Popen([sys.executable,'-I','-B',str(bridge),nonce],env=env,cwd=ROOT,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,encoding='utf-8',errors='replace');events=queue.Queue()
    def drain():
        for line in proc.stdout:
            try:item=json.loads(line)
            except ValueError:continue
            if isinstance(item,dict) and item.get('event') in ('input','verified','error','failed'):events.put(item)
        events.put(None)
    threading.Thread(target=drain,daemon=True).start()
    def wait(kind,timeout):
        obj=events.get(timeout=timeout)
        if not obj or obj.get('event')!=kind:raise ValueError('IM_'+kind.upper()+'_MISSING')
        return obj
    try:
        msg=wait('input',120); convo=msg.get('conversation','');source=msg.get('message_id','')
        if (msg.get('org_id'),msg.get('employee'),msg.get('text'))!=('A','A-sales',prompt) or not re.fullmatch('[\\w-]{1,160}',convo) or not re.fullmatch('[\\w-]{1,160}',source):raise ValueError('IM_INPUT_BINDING')
        answer,dsh=turn['one_turn'](msg['text'],msg['org_id'],msg['employee'],convo)
        if answer!='DE-'+nonce or dsh['finish']!=['completed']:raise ValueError('DSH_INCOMPLETE')
        proc.stdin.write(json.dumps({'conversation':convo,'message_id':source,'answer':answer})+'\n');proc.stdin.flush()
        receipt=wait('verified',85); rid=receipt.get('answer_id','');
        if receipt.get('result') is not True or receipt.get('sql_matched') is not True or receipt.get('employee')!='A-sales' or receipt.get('conversation')!=convo or not re.fullmatch('[\\w-]{1,160}',rid) or rid==source:raise ValueError('IM_READBACK_BINDING')
        proc.stdin.close(); rc=proc.wait(timeout=35)
        if rc!=0:raise ValueError('IM_EXIT_'+str(rc))
        return {'scope':'isolated Cumora DM -> dedicated DSH -> configured model -> same DM; synthetic humans, test deployment','im_input_id':source,'im_answer_id':rid,'im_conversation':convo,'im_author':'A-sales','sql_verified':True,'im_exit':rc,'dsh':dsh}
    finally:
        if not proc.stdin.closed:proc.stdin.close()
        if proc.poll() is None:
            try:proc.wait(timeout=8)
            except subprocess.TimeoutExpired:proc.terminate();proc.wait(timeout=10)
if __name__=='__main__':
    try:print(json.dumps(main()));sys.exit(0)
    except Exception as e:print(json.dumps({'scope':'isolated Cumora + DSH','error':str(e) if isinstance(e,(ValueError,turn['TurnFailure'])) else type(e).__name__}));sys.exit(1)
