"""Group-only weekly contribution. The provider must render exactly its own permitted metric."""
import runpy,sys
from pathlib import Path
from tempfile import TemporaryDirectory

def run():
    base=runpy.run_path('/app/g01-turn.py');need=base['_need'];cfg,port=base['_scope']();req=base['_decode'](sys.stdin.buffer.read(65537),65536)
    need(type(req) is dict and set(req)=={'room','employee','instance','org','text'} and req['room']==cfg['group'] and all(req[k]==cfg[k] for k in ('org','employee','instance')) and type(req['text']) is str and 0<len(req['text'])<=4000,'GROUP_SCOPE')
    metric,label,other={'A-sales':('sales','销售额','refunds'),'A-finance':('refunds','退款额','sales')}[cfg['employee']]
    with TemporaryDirectory(prefix='contribution-',dir='/state') as state:
        answer,proof=base['_engine']().answer(base['ACTIVE'],Path(state),'http://127.0.0.1:%d/v1'%port,'请只报告本周'+label+'。',cfg['org'],cfg['employee'],cfg['group'],req['text'],[])
    public=base['_project'](cfg,req,answer,proof,expected_calls=1);value=proof['calls'][0]['result'];need(set(value)=={'sales','refunds','net'} and type(value[metric]) is int and value[other]==0 and answer=='本周%s%d元。'%(label,value[metric]),'WRONG_DISCLOSURE')
    return base['_encode'](public)

if __name__=='__main__':
    try:sys.stdout.buffer.write(run()+b'\n')
    except Exception:sys.exit(2)
