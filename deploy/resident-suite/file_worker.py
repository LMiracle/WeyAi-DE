"""Rebuild only the employee API consumer from the pinned pilot archive."""
from pathlib import Path
import sys,hashlib,zipfile,io
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'de-server/pilot'))
import pilot_bundle

def worker():
    if not (ROOT/'dist/pilot-online-622013b0ae200c7e.zip').exists():
        pilot_bundle.ROOT=ROOT/'dist/Pilot-v1.2-cc8e92b6'
    files=pilot_bundle.read_online()
    source=files['tenant_worker.py'].decode()
    def change(a,b):
        nonlocal source
        if source.count(a)!=1:raise ValueError('WORKER_SOURCE_DRIFT')
        source=source.replace(a,b)
    change("row.get('kind')=='text' and not row.get('attachments') and not row.get('attachment') and safe_body(row['body'])", "row.get('kind') in ('text','file','attachment','image') and (not row['body'] or safe_body(row['body']))")
    change("'human','text',row['body']", "'human',row['kind'],row['body']")
    change("return row['body'],row.get('quoted_message_id')", "return row['body'] or '[附件]',row.get('quoted_message_id')")
    change("not safe_body(row.get('body'))", "not safe_body(row.get('body') or '[附件]')")
    change("hashlib.sha256(row['body'].encode())", "hashlib.sha256((row['body'] or '[附件]').encode())")
    change("and p['rules']==ONLINE_RULE", "and type(p['rules']) is str")
    change("self.persona='你是销售数字员工，协助负责人完成文本任务。'+ONLINE_RULE", "self.persona='你是'+p['name']+'。按本机签名员工档案处理负责人私聊。'")
    engine=files['weekly_engine.py']
    assert b'min(32, deadline-' in engine and b'deadline = time.monotonic()+55' in engine
    files['weekly_engine.py']=engine.replace(b'min(32, deadline-',b'min(140, deadline-').replace(b'deadline = time.monotonic()+55',b'deadline = time.monotonic()+165')
    compile(source,'tenant_worker.py','exec');files['tenant_worker.py']=source.encode()
    out=io.BytesIO()
    with zipfile.ZipFile(out,'w') as z:
        for key,value in sorted(files.items()):
            info=zipfile.ZipInfo(key);info.create_system=3;z.writestr(info,value)
    raw=out.getvalue();pin=dict(pilot_bundle.ONLINE_PIN,sha256=hashlib.sha256(raw).hexdigest(),worker=hashlib.sha256(files['tenant_worker.py']).hexdigest())
    bundle=Path(pilot_bundle.__file__).read_text(encoding='utf8')
    if bundle.count(str(pilot_bundle.ONLINE_PIN))!=1:raise ValueError('PIN_DRIFT')
    return {'dist/pilot-online-'+pin['sha256'][:16]+'.zip':raw,'de-server/pilot/pilot_bundle.py':bundle.replace(str(pilot_bundle.ONLINE_PIN),str(pin)).encode()}
if __name__=='__main__':print(list(worker()))
