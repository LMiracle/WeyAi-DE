"""Offline, independent check; verify the public package, SQL/UI links, tool IDs and sales arithmetic."""
import csv,hashlib,json,sqlite3,sys,zipfile
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];FIX=ROOT/'qa/fixtures/sales-week';

def need(ok,why):
    if not ok:raise ValueError(why)

def sha(b):return hashlib.sha256(b).hexdigest()
def key(v):return sha(json.dumps(v,ensure_ascii=False,separators=(',',':'),sort_keys=True).encode())
def filehash(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def truth():
    window=json.loads((FIX/'manifest.json').read_bytes())['window'];c=sqlite3.connect(':memory:')
    try:
        c.executescript('create table sales(id text,dt text,region text,cny int); create table refunds(id text,oid text,dt text,cny int);')
        for n in ('sales','refunds'):
            with (FIX/(n+'.csv')).open(encoding='utf-8-sig',newline='') as f:reader=csv.reader(f);next(reader);c.executemany('insert into '+n+' values(?,?,?,?)',reader)
        q='''with amounts as (select region,cny s,0 r from sales where julianday(dt)>=julianday(:s) and julianday(dt)<julianday(:e) union all select a.region,0,f.cny from refunds f join sales a on a.id=f.oid where julianday(f.dt)>=julianday(:s) and julianday(f.dt)<julianday(:e)) select region,sum(s),sum(r),sum(s-r) from amounts group by region''';g={a:dict(sales=b,refunds=d,net=n) for a,b,d,n in c.execute(q,dict(s=window['start'],e=window['endExclusive']))};return dict(total={k:sum(d[k] for d in g.values()) for k in ('sales','refunds','net')},region=g)
    finally:c.close()

def check(directory):
    w=json.loads((directory/'receipt.json').read_bytes());need(w.get('mode')=='accept' and w.get('cleanup_verified') is True and w.get('sources_unchanged') is True and w.get('exit')==0,'not a completed weekly test');r=w['result'];need(r['status']=='PASS_A03_INSTALLED_WEB_WEEKLY_LOCAL','different scenario');a=r['addon'];p=r['base_install'];t=truth();need(r['provider']=='scripted-loopback' and r['external_model_requests']==0,'model scope');need(p['release']==p['approval_digest']==p['installed_digest']==a['base_release']==r['base_release'] and p['apply_count']==1,'release mismatch');need(r['addon_denied']=={'before_approval':'NOT_APPROVED','other_org':'NOT_FOUND'} and [j[0] for j in r['addon_journal']]==['staged','approved','dispatch_reserved','weekly_installed'] and r['addon_journal'][1][1]!=r['addon_journal'][2][1],'addon authorization')
    for n,rel in [('runtime_sha256','verify13-bundle-20261208T145408Z-2b6a14/artifact/candidate.zip'),('employee_sha256','verify13-installed-211004c2b9c85815/layer/employee.zip')]:need(filehash(ROOT/'qa/evidence'/rel)==r['archives'][n],'base archive drift')
    der=(directory/'issuer-public.der').read_bytes();need(sha(der)==r['addon_key_sha256'] and filehash(directory/'weekly.zip')==a['addon_sha256'],'addon archive drift')
    from cryptography.hazmat.primitives.serialization import load_der_public_key
    with zipfile.ZipFile(directory/'weekly.zip') as z:
        msg=z.read('manifest.json');load_der_public_key(der).verify(z.read('manifest.sig'),msg);manifest=json.loads(msg);need(manifest['files']==a['files'] and set(z.namelist())==set(a['files'])|{'manifest.json','manifest.sig'},'signed member set');
        for n,h in a['files'].items():
            folder='de-client/weekly-addon/' if n.endswith('.py') else 'de-client/tools/weekly-sales/';need(sha(z.read(n))==h==w['sources'][folder+n],'signed member mismatch')
    need(t==r['oracle'] and a['data_sha256']=={n:filehash(FIX/n) for n in ('sales.csv','refunds.csv')},'independent oracle');turns=r['turns'];sql=r['sql'];wire=r['model_steps'];need(len(turns)==r['committed_pairs']==3 and sql==r['last_db_rows'] and len(sql)==len(set(x['id'] for x in sql))==6 and [x['kind'] for x in wire]==['greeting','call','answer','call','answer'] and not r['model_errors'],'cardinality');ids=[];sids=set()
    for ix,u in enumerate(turns):
        web=u['web'];wk=u['worker'];post=u['posted'];q,ans=sql[2*ix:2*ix+2];need(q['body']==('你好','汇总本周销售','再按区域拆开')[ix] and q['quote'] is None and q['author']==web['authMeId']==r['owner']==p['config_owner'] and web['memberRole']=='member' and ans['author']=='A-sales','actors');need(web['room']==post['room']==q['room']==ans['room']==r['room'] and web['origin']==post['origin']==wk['origin']==q['id']==ans['quote'] and web['reply']==post['reply']==wk['reply']==ans['id'] and web['chromiumSandbox'] and web['quoteJump'],'visible reply link');need(wk['sdk_exit']==post['sdk_exit']==0 and wk['history_pairs']==ix,'SDK history');sids.add(wk['session'])
        if not ix:need(wk['calls']==[],'greeting read data');continue
        c,=wk['calls'];sel,cont=wire[ix*2-1:ix*2+1];v=('total','region')[ix-1];need(c['id']==sel['id']==cont['id'] and c['view']==sel['view']==v and c['result_sha256']==key(t[v]) and c['read_files']==['sales.csv','refunds.csv'] and cont['result']==t[v] and ans['body']==cont['answer'],'wrong tool or result');ids.append(c['id'])
    need(sids=={'de-'+key(['A','A-sales',r['room']])[:24]} and len(set(ids))==2,'session or invocation mismatch');return dict(room=r['room'],messages=len(sql),native_calls=ids,verified_from_csv=t,scope='local provider',cleanup=True)

if __name__=='__main__':print(json.dumps(check(Path(sys.argv[1])),ensure_ascii=False))
