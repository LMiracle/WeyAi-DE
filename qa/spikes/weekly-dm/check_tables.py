"""Offline verifier; reads the independent oracle only in the verifier."""
import hashlib,json,sys
from pathlib import Path
H=Path(__file__).resolve().parent;F=H.parents[1]/'fixtures/sales-week';e=json.loads((Path(sys.argv[1])/'table-evidence.json').read_bytes());o=json.loads((F/'expected.json').read_bytes());manifest=json.loads((F/'manifest.json').read_bytes());assert [v[0] for v in e['containers']]==[o['total'],o['byRegion']];assert all(x['redExit']!=0 and x['green']['exit_code']==0 and 'OK' in x['green']['output'] for x in e['tdd'].values());assert e['fixture']['exit_code']==0
for _,a in e['containers']:
 assert a['uid']==65534 and a['readOnly'] and a['network']=='none' and sorted(a['files'])==['refunds.csv','sales.csv'];assert a['window']==[manifest['window']['start'],manifest['window']['endExclusive']];assert all(a['sha256'][k]==manifest['files'][k]==hashlib.sha256((F/k).read_bytes()).hexdigest() for k in a['files']);assert a['basis']==o['basis']
print('PASS: 2 isolated tool results vs independent oracle, input digests, scope and red/green receipts')
