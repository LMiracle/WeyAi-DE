"""Offline RC7 stability receipt. Incomplete runs are never a PASS."""
import collections,hashlib,json,math,sys
from pathlib import Path


def audit(path,minimum):
    raw=path.read_bytes();rows=[json.loads(line) for line in raw.splitlines()]
    assert rows[0]['event']=='begin' and rows[-1]['event']=='pass','missing terminal receipt'
    assert all(a['elapsed']<=b['elapsed'] for a,b in zip(rows,rows[1:]))
    counts=collections.Counter(r['event'] for r in rows)
    assert counts['begin']==counts['pass']==1
    assert counts.keys()<={'begin','sent','reply','resource','model-entered','restarted','pass'}
    phases=collections.defaultdict(list);sent={};replies={};seen=set();resources=collections.defaultdict(list)
    for r in rows:
        event=r['event']
        if event=='sent':
            assert r['mid'] not in sent
            sent[r['mid']]=r;phases[r['phase']].append(r['employee'])
        elif event=='reply':
            assert r['mid'] in sent and r['mid'] not in replies and r['reply'] not in seen
            seen.add(r['reply']);replies[r['mid']]=r
        elif event=='resource' and (r['phase']=='restart' or r['phase'].startswith('run')):
            resources[r['employee']].append(r)
    end=rows[-1];owners=set(rows[0]['initial']);assert len(owners)==2
    assert sent.keys()==replies.keys() and len(sent)==end['messages']==end['replies']
    steady=['run'+str(i) for i in range(end['rounds'])];assert steady
    for phase in ['warm','offline','backlog','restart',*steady]:
        assert len(phases[phase])==2 and set(phases[phase])==owners,phase
    assert counts['model-entered']==counts['restarted']==end['interrupted']
    assert end['backlogMs']==[replies[k]['ms'] for k,r in sent.items() if r['phase']=='backlog']
    assert all(r['ms']>=0 for r in replies.values())
    if end['interrupted']:
        assert set(phases['interrupt0']+phases['peer0'])==owners
        assert end['interrupted']==1 and len(phases['interrupt0'])==len(phases['peer0'])==1
        a,b=[r for r in rows if r['event'] in ('model-entered','restarted')]
        assert a['event']=='model-entered' and len(a['container'])>=12
        assert rows[0]['initial'][phases['interrupt0'][0]][0].startswith(a['container'])
        assert a['container']==b['container'] and a['restarts']+1==b['restarts']
    assert len(sent)==2*(4+len(steady)+end['interrupted'])
    ms=sorted(replies[mid]['ms'] for mid,r in sent.items() if r['phase'] in steady)
    assert ms[math.ceil(.95*len(ms))-1]==end['p95ms']
    assert end['steadySeconds']>=minimum and end['elapsed']-min(x['elapsed'] for x in sent.values() if x['phase']=='run0')>=minimum-1
    # The timer starts after both restart samples and before the first send completes.
    start_bound=max(r['elapsed'] for r in rows if r.get('phase')=='restart' and r['event']=='resource')
    assert end['steadySeconds']<=end['elapsed']-start_bound+0.51
    assert set(resources)==owners
    peaks={}
    for e in owners:
        rr=resources[e];assert [x['phase'] for x in rr]==['restart',*steady]
        peaks[e]=dict(peakMiB=round(max(x['memory'] for x in rr)/1048576,2),dataGrowth=rr[-1]['data']-rr[0]['data'])
    return dict(sha256=hashlib.sha256(raw).hexdigest(),project=rows[0]['project'],normal=len(sent)-end['interrupted'],summary=end,resources=peaks)

if __name__=='__main__':
    if not __debug__:raise SystemExit('assertions required')
    print(json.dumps(audit(Path(sys.argv[1]),int(sys.argv[2])),indent=2))
