"""Read-only RC7 rotation evidence; never dispatch an employee operation."""
import ast,hashlib,json,re,sys
from pathlib import Path

def summary(path):
    raw=path.read_bytes();text=raw.decode('utf8')
    starts=re.findall(r'^START (move|rollback) ([0-9a-f]{64}) (sha256:[0-9a-f]{64})',text,re.M)
    assert [r[0] for r in starts]==['move','rollback'] and starts[0][1:]==starts[1][1:]
    parts=text.split('START ')[1:];assert len(parts)==2
    result={};seen=set()
    for (mode,pin,worker),part in zip(starts,parts):
        assert part.strip().endswith('PASS RC6 bundle '+mode)
        assert 'PASS signed key revision, retired key rejected, restart baseline renewed' in part
        assert 'PASS Chrome external '+('completed' if mode=='move' else 'recovered') in part
        entries=re.findall(r'^PASS authenticated routes (\w+) (\{.*?\})',part,re.M)
        assert [stage for stage,_ in entries]==['before','rotated','cold']
        calls={stage:ast.literal_eval(counts) for stage,counts in entries}
        record,=re.findall(r'^PASS IM unique quotes and authenticated model calls before/during/after (\{.*?\}) KB denied/granted/preserved/revoked',part,re.M)
        ids=ast.literal_eval(record);assert set(ids)=={'before','rotated','cold','during','after'}
        assert len(set(ids.values()))==5 and seen.isdisjoint(ids.values());seen.update(ids.values())
        for stage,counts in calls.items():
            assert counts['identity']==2 and counts['manual']==1 and counts['aux']>0 and counts['embedding']>0
            label,=set(counts)-{'identity','manual','aux','embedding'}
            assert label.endswith('-'+stage) and counts[label]==1
        result[mode]=dict(routes=calls,messages=ids)
    return dict(log=hashlib.sha256(raw).hexdigest(),archive=pin,worker=worker,unique=len(seen),cases=result)

if __name__=='__main__':
    if not __debug__:raise SystemExit('assertions required')
    print(json.dumps(summary(Path(sys.argv[1])),indent=2))
