"""Exercise the public JSONL protocol while another independent --fixture runs to completion."""
import json
import subprocess
import sys
from pathlib import Path

HERE=Path(__file__).resolve().parent
CMD=[sys.executable,'-I','-B',str(HERE/'driver.py')]

def test():
    with subprocess.Popen(CMD+['--jsonl'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL) as server:
        def rpc(op,source=None,text=None):
            m={'op':op};m.update({} if source is None else {'source':source,'text':text})
            server.stdin.write((json.dumps(m)+'\n').encode());server.stdin.flush()
            r=json.loads(server.stdout.readline());assert r.get('op')==op,r.get('failure','unexpected_response');return r['result']
        try:
            a=rpc('start')
            # First namespace is live, waiting for ask, while the second completes.
            raw=subprocess.run(CMD+['--fixture'],capture_output=True,timeout=320,check=True)
            fixture=json.loads(raw.stdout);assert fixture['sqlVerified'] and fixture['viewsVerified']
            mgr=rpc('ask',a,'按退款日统计，并把退款单列吗？');assert mgr['question_id']==mgr['reply_to']!=mgr['message_id']
            f=rpc('total',a,'本周销售230元，退款30元，净额200元。')
            proof=rpc('regions',f,'华东：销售150元，退款20元，净额130元；华南：销售80元，退款10元，净额70元。')
            assert server.wait(timeout=25)==0 and not server.stdout.read() and proof['sqlVerified'] and proof['viewsVerified']
            assert fixture['namespace']!=proof['namespace'] and set(fixture['persistedOrder']).isdisjoint(proof['persistedOrder'])
            for key in ('requester','manager'):assert fixture['views'][key]['conversation']!=proof['views'][key]['conversation']
            return {'scope':'offline parent JSONL + overlapping independent IM fixture; neither uses DSH or model','overlapVerified':True,'fixture':fixture,'jsonl':proof}
        finally:
            server.stdin.close()
            if server.poll() is None:server.wait(timeout=260)

if __name__=='__main__':
    assert sys.argv[1:] in ([],['--save']);result=test()
    if sys.argv[1:]:
        directory=HERE/'evidence';directory.mkdir(exist_ok=True);out=directory/(result['jsonl']['namespace']+'.json')
        with out.open('x',encoding='utf8') as f:json.dump(result,f,ensure_ascii=False,indent=2);f.write('\n')
        print(out)
    print(json.dumps({k:result[k] for k in ('scope','overlapVerified')}))
