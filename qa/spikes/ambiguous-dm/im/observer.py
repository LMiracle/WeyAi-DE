"""QA supervisor: human event fd != namespace stdout. Verify via NEW read-only PG sessions."""
import csv, hashlib, io, json, os, re, subprocess, sys, traceback
from pathlib import Path

H=Path(__file__).resolve().parent
READER={'requester':'A-requester','peer':'A-peer','manager':'A-manager'}
EMP='A-sales'; MGR='A-manager'; CLAR='请引用你要确认的那条问题，再说明退款是否扣除。'
ASK={'A-requester':('帮我汇总本周销售总计。','汇总本周销售总计时，退款是否扣除？'),'A-peer':('帮我按区域汇总本周销售。','按区域汇总本周销售时，退款是否扣除？')}
ID=re.compile(r'[A-Za-z0-9_-]{1,128}')
def check(b,msg):
    if not b:raise ValueError(msg)
def emit(x): print(json.dumps(x,ensure_ascii=True,separators=(',',':')),flush=True)
def row(msg,author,text,quote=None): return dict(id=msg,author=author,text=text,quote=quote)
def posted(s,dm,msg,quote=None):
    check(s==dict(event='message.posted',companyId='A',conversationId=dm,authorId=EMP,messageId=msg,quotedMessageId=quote),'side_effect')

def snapshot(mount,project,views,perm,phase):
    ds=[v['conversation'] for v in views.values()]+[perm['orgBOwnDm']];check(set(views)==set(READER) and len(set(ds))==4 and all(ID.fullmatch(d) for d in ds),'dms')
    opt={'r':views['requester']['conversation'],'p':views['peer']['conversation'],'m':views['manager']['conversation'],'b':perm['orgBOwnDm']}
    for key,digest in [('sales','727d90f0739e42f8c1702bd48d419ed06720bb276c56a85762fa73f519b3a36d'),('refunds','95d4eac6eb4b949e9c8e2739c6d47d7e6f1a9344854f7e2f1c9b9dc5862f7533')]:
        opt[key]='[]' # No sales files read before a chosen reply has actually been delivered.
        if phase=='final':
            raw=(project/'qa/fixtures/sales-week'/(key+'.csv')).read_bytes();check(hashlib.sha256(raw).hexdigest()==digest,'oracle_digest');opt[key]=json.dumps(list(csv.DictReader(io.StringIO(raw.decode()))),ensure_ascii=True)
    cmd=['setpriv','--reuid=postgres','--regid=postgres','--clear-groups','/usr/lib/postgresql/16/bin/psql','-XAtq','-w','-h',str(mount/'socket'),'-p','35432','-d','t03_test','-v','ON_ERROR_STOP=1']
    for k,v in opt.items():cmd+=['-v',k+'='+v]
    p=subprocess.run(cmd+['-f',str(H/'readback.sql')],input=b'',capture_output=True,timeout=15,env={'PATH':'/usr/sbin:/usr/bin:/bin','LANG':'C.UTF-8'});check(p.returncode==0,'psql_'+phase);s=json.loads(p.stdout)
    for k,v in views.items():check(s['histories'][v['conversation']]==dict(members=sorted([READER[k],EMP]),rows=v['rows']),'sql_member_rows')
    check(s['bOwnMembers']==['B-requester','B-sales'] and s['bOwnPosts']==0 and s['assigned']==1 and s['llmCalls']==s['agentRuns']==0,'sql_deployment')
    check(s['roles']==dict.fromkeys(READER.values(),'member'),'sql_user_roles')
    check(perm['orgBOwnHistory']==perm['memberHistory']==200 and perm['orgBOwnPosts']==0,'member_positive')
    check({(a['reader'],a['dm'],a['status']) for a in perm['denied']}=={(r,views[k]['conversation'],404) for k,n in READER.items() for r in [*READER.values(),'B-requester'] if n!=r} and len(perm['denied'])==9,'member_denials')
    return s

def verify(mid,cur,conf,s,phase):
    v=cur['views'];orig=mid['origins'];m=mid['managerDm'];q=mid['questions'];u=mid['ambiguousId'];c=mid['clarifyId'];bs={b['origin']['author']:b for b in mid['binds']};check(len(orig)==len(q)==len(bs)==2,'bindings');check(mid['decision']=='clarify' and mid['pendingCount']==2,'ambiguity')
    mids=[];expected={};ids=[]
    for o,qid,who,key in zip(orig,q,ASK,('requester','peer')):
        dm=o['conversation'];src=o['message_id'];txt,ask=ASK[who]
        check(o==dict(org_id='A',employee=EMP,author=who,conversation=v[key]['conversation'],message_id=src,text=txt),'origin')
        b=bs[who];check(b['origin']==o and b['binding']==dict(orgId='A',employeeId=EMP,ownerId=MGR,managerDm=m,questionId=qid,originDm=dm,originId=src,requesterId=who) and b['question']==ask,'question_origin_pair');posted(b['sideEffect'],m,qid)
        expected[key]=[row(src,who,txt)];mids.append(row(qid,EMP,ask));ids.append(src)
    posted(mid['clarifyEffect'],m,c,u);mids.extend([row(u,MGR,'扣除'),row(c,EMP,CLAR,u)]);order=ids+q+[u,c];replies=dict.fromkeys(ASK,0)
    def audit(a,msg,quote,action,n):
        check(a==dict(event=dict(orgId='A',employeeId=EMP,authorId=MGR,dm=m,messageId=msg,quoteId=quote,text='扣除'),authority=dict(currentOwnerId=MGR,ownerIsMember=True,employeeActive=True),members=sorted([EMP,MGR]),action=action,pendingCount=n),'native_authority')
    audit(mid['audit'],u,None,'clarify',2)
    if phase!='mid':
        d=conf['chosen'];who=d['requesterId'];b=bs[who]['binding'];cid=d['decisionId'];qid=b['questionId'];check(d==dict(action='resume',originDm=b['originDm'],originId=b['originId'],requesterId=who,questionId=qid,decisionId=cid),'chosen_binding')
        mids.append(row(cid,MGR,'扣除',qid));order.append(cid);audit(conf['authorityAudit'],cid,qid,'resume',1);audit(conf['replayAudit'],cid,qid,'ignore',1);check(conf['replay']['action']=='ignore' and conf['pendingCount']==1,'replay')
    if phase=='final':
        fid=cur['finalReplyId'];posted(cur['effect'],d['originDm'],fid,d['originId']);key=next(k for k,h in READER.items() if h==who);saved=next(r for r in v[key]['rows'] if r['id']==fid);expected[key].append(row(fid,EMP,saved['text'],d['originId']));replies[who]=1;order.append(fid);check(cur['pendingCount']==1,'pending_after_send')
        val=s['amounts'];check(set(val)=={'华东','华南','total'},'oracle_groups')
        def fmt(x):return '销售{sales}元，退款{refunds}元，净额{net}元'.format(**x)
        allowed=['本周'+fmt(val['total'])+'。'] if who=='A-requester' else ['；'.join(k+'：'+fmt(val[k]) for k in keys)+'。' for keys in [('华东','华南'),('华南','华东')]]
        check(saved['text'].replace(' ','') in allowed,'sql_amounts')
    expected['manager']=mids;check(v['manager']['conversation']==m and all(v[k]['rows']==rs for k,rs in expected.items()),'stream_shape')
    check(len(order)==len(set(order)) and all(ID.fullmatch(i) for i in order) and s['persistedOrder']==order,'persisted_order');check(s['employeePosts']==(4 if phase=='final' else 3) and s['originEmployeeReplies']==replies,'sql_no_extra_reply')

def main():
    mount=Path(sys.argv[1]);nonce=sys.argv[2];project=Path(sys.argv[3]);assert mount.name=='ns-'+nonce and re.fullmatch('[0-9a-f]{16}',nonce)
    # Hide host chatter; give only its fd3 protocol to us. The parent does not share this pipe.
    p=subprocess.Popen(['/bin/bash','--noprofile','--norc','-c','exec 3>&1; exec "$@" >/dev/null 2>&1','a04',*sys.argv[4:]],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,close_fds=True)
    def frame(event):
        raw=p.stdout.readline(65537);check(raw.endswith(b'\n') and len(raw)<=65536,'host_eof');
        if raw==b'@host_setup_failed\n':raise ValueError('host_setup_failed')
        x=json.loads(raw);
        if x.get('event')=='failure' and re.fullmatch('[a-z0-9_]+',x.get('code','')):raise ValueError(x['code'])
        check(x.get('event')==event,'host_phase');return x
    mid=frame('mid');perm=mid['permissions'];s=snapshot(mount,project,mid['views'],perm,'mid');verify(mid,mid,None,s,'mid');s.pop('amounts');mid.update(sqlVerified=True,viewsVerified=True,sql=s,namespace=mount.name,replyContextSha256=hashlib.sha256((mount/'test/reply-context.mjs').read_bytes()).hexdigest());emit(mid)
    conf=frame('confirmation');s=snapshot(mount,project,conf['views'],perm,'confirmation');verify(mid,conf,conf,s,'confirmation');emit(dict(event='confirmed',**conf['chosen'],pendingCount=conf['pendingCount'],authorityAudit=conf['authorityAudit'],replay=conf['replay'],replayAudit=conf['replayAudit'],sqlVerified=True,sqlBackendPid=s['backendPid']))
    end=frame('final');check(p.wait(timeout=18)==0,'host_exit');s=snapshot(mount,project,end['views'],end['permissions'],'final');verify(mid,end,conf,s,'final');emit(dict(**end,namespace=mount.name,sqlVerified=True,viewsVerified=True,sql=s,origins=mid['origins'],questions=mid['questions'],managerDm=mid['managerDm'],resume=conf['chosen'],replay=conf['replay'],midpointSqlAt=mid['sql']['at']))

if __name__=='__main__':
    try:main()
    except Exception as e:
        code=str(e) if type(e) is ValueError and re.fullmatch('[a-zA-Z0-9_]+',str(e)) else type(e).__name__+'_'+str(traceback.extract_tb(e.__traceback__)[-1].lineno)
        emit(dict(event='failure',code=code));sys.exit(2)
