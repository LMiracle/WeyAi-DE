"""Read-only/offline: no app, Docker, model, API or package manager. Python stdlib + local Git tree."""
from pathlib import Path as P
import hashlib,json,base64,subprocess as sp,sys,tarfile,struct,re
H=P(__file__).resolve().parent;R=H.parents[2];E=R/'qa/evidence/t04-weekly-ui-20261208-122824';U=R/'de-im/.t02-cache/upstream';D=H/'work';full=sys.argv[1:]==['--cache'];assert full or not sys.argv[1:]
def j(n):return json.loads((E/n).read_bytes())
def sha(b):return hashlib.sha256(b).hexdigest()
def git(*args):return sp.check_output(['git','--no-lazy-fetch','-C',str(U),*args])
assert __debug__, 'do not use -O';pin='c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b';assert git('rev-parse','v0.18.10^{commit}').decode().strip()==pin;tree={}
for l in git('ls-tree','-rz',pin).split(b'\0'):
    if l:a,k=l.decode().split('\t');tree[k]=a.split()[-1]
source=j('source.json');dependencies=j('dependencies.json');assert not source['errors'] and not dependencies['errors'];sources={i['path']:i for i in source['items']};assert tree['package-lock.json']==sources['package-lock.json']['gitBlob'];lock=(R/'de-im/.t02-cache/runtime/package-lock.json').read_bytes();assert sha(lock)==source['lockSha256']==dependencies['lockSha256']=='fab1d7443a7b97869415b280b7c53296a52d9efeed7f7a20ea27fb8fcdef2c72'; pkgs=json.loads(lock)['packages'];assert {f for f in tree if f.startswith(('src/','shared/','public/'))}-set(sources) in (set(),{'public/starter-avatars/bram.png'})
for r in sources.values():
    assert tree[r['path']]==r['gitBlob'];
    if full:
        d=(D/'source'/r['path']).read_bytes();assert sha(d)==r['sha256'] and hashlib.sha1(b'blob '+str(len(d)).encode()+b'\0'+d).hexdigest()==r['gitBlob']
for n in dependencies['items']:
    p=pkgs[n['path']];assert p['resolved']==n['url'] and p['version']==n['version'] and 'sha512-'+base64.b64encode(bytes.fromhex(n['sha512'])).decode()==p['integrity']
    if full:assert hashlib.sha512((D/'tar'/n['sha512']).read_bytes()).hexdigest()==n['sha512']
b=j('build.json');archive=E/'official-ui-dist.tar.gz';assert sha(archive.read_bytes())==b['archiveSha256'];files={f['path']:f for f in b['files']};actual={}
with tarfile.open(archive) as tar:
    for m in tar:
        if m.isfile():assert m.name.startswith('dist/');actual[m.name[5:]]=sha(tar.extractfile(m).read())
assert actual=={k:v['sha256'] for k,v in files.items()};sql=j('fixture-sql.json');parent=R/'qa/evidence/t04-weekly-dm-20261208-115506/live-combined.json';live=json.loads(parent.read_bytes());old=live['result']['im'];assert live['exit']==0 and live['mode']=='--live' and old['sqlVerified'] and sql['namespace']!=old['namespace'];assert sha(parent.read_bytes())=='e3dd8556c787f4bd05fbe92a19144c8379309ad82afe746ac278bc520da85344' and sql['amountsCNY']==old['amountsCNY'] and sql['sqlVerified'] and sql['viewsVerified'] and sql['sqlAndRenderedRowsMatched'];assert [sql[k] for k in ['employeePosts','assignedDevices','cumoraLlmCalls','cumoraAgentRuns','memberHistory','sameOrgNonmemberHistory','orgBHistory','orgBOwnHistory']]==[3,1,0,0,200,404,404,200];ids=[];nums={}
for role,count in [('requester',4),('manager',2)]:
    ui=j(role+'.json');sv=sql['views'][role];oldview=old['views'][role];rows=sv['rows']; assert len(rows)==len(ui['rows'])==len(oldview['rows'])==count and ui['authMeId']=='A-'+role and ui['memberRole']=='member' and ui['company']=='A' and ui['dmListClick'] and ui['observedHistoryStatus']==200 and sv['conversation']==ui['conversation']!=oldview['conversation'];assert ui['assets'] and all(k in files and files[k]['sha256']==h for k,h in ui['assets'].items());expected=[];idx={v['id']:i for i,v in enumerate(rows)};oldidx={v['id']:i for i,v in enumerate(oldview['rows'])}
    for r,v,l in zip(rows,ui['rows'],oldview['rows']):
        assert ui['size']==[1496,1100] and ui['chromiumSandbox'] and not ui['pageErrorCount'] and not ui['unavailableImages'] and v['fullyPaintedBody'] and (not r['quote'] or v['fullyPaintedQuote']);assert all(r[k]==v[k] for k in ('id','author','quote')) and r['author']==l['author'] and idx.get(r['quote'])==oldidx.get(l['quote']);assert v['textSha256']==(sha(r['text'].encode()) if 'text' in r else r['textSha256']);ids.append(v['id']);
        if 'text' in l:assert re.sub(r'\s+','',r['text'])==re.sub(r'\s+','',l['text'])
        if r['quote']:assert r['quote'] in idx;expected.append({'from':v['id'],'target':v['quote'],'flashObserved':True})
    assert expected==ui['jumpClicks'];pix=(E/ui['file']).read_bytes();assert pix[:8]==b'\x89PNG\r\n\x1a\n' and list(struct.unpack('>II',pix[16:24]))==ui['size'] and sha(pix)==ui['sha256'];nums[role]=len(expected)
assert nums=={'requester':2,'manager':1} and len(set(ids))==6 and set(ids)==set(sql['persistedOrder']) and not(set(ids)&set(old['persistedOrder']));print(json.dumps({'result':'PASS','mode':'cache+receipts' if full else 'receipts','sourceFiles':len(sources),'lockedPackages':len(dependencies['items']),'buildFiles':len(files),'roles':['A-requester','A-manager'],'rows':[4,2],'quoteClicks':nums,'photosVerified':2,'sqlMatched':True,'sameLiveRun':False,'parentLiveSha256':sha(parent.read_bytes())},ensure_ascii=True))
