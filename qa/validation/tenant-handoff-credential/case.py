"""A-07 permission handoff: only disposable devices, no messages, no credentials in receipts."""
from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import closing
from http.client import HTTPConnection
import importlib.util,json,os,re,sqlite3,subprocess as sp,sys,time,traceback
HERE=Path(__file__).resolve().parent;QA=HERE.parent;ROOT=HERE.parents[2];sys.path.insert(0,str(QA/'tenant-runtime'));import scenario as rt
need=rt.need
spec=importlib.util.spec_from_file_location('leases',ROOT/'de-server/lifecycle/lifecycle.py');life=importlib.util.module_from_spec(spec);spec.loader.exec_module(life)
SALE='A-sales';PEER='A-finance'; WS='A'; TENANT='de-handoff-org'; CLOCK=time.monotonic

def install_meter():
    original=rt.g_im._prepare
    def prepare(helper,folder):
        original(helper,folder);p=folder/'resident.sh';s=p.read_text();anchor='stage=postgres\n';need(s.count(anchor)==1,'SERVER_PATCH');p.write_text(s.replace(anchor,'(cd "$M/test"; git apply --check "$project/de-im/patches/employee-group-membership-read.patch"; git apply "$project/de-im/patches/employee-group-membership-read.patch")\n'+anchor));p=folder/'host.fixture';s=p.read_text();anchor="app.use('/api',api); app.use('/runtime',runtimeRouter)";need(s.count(anchor)==1,'SERVER_OBSERVER');p.write_text("import {appendFileSync} from 'node:fs'\n"+s.replace(anchor,"""app.use((req,res,next)=>{
      if(req.method==='GET' && req.path==='/runtime/wake-stream'){
        appendFileSync('../home/stream-edges','open\\n',{mode:0o600});
        res.once('finish',()=>appendFileSync('../home/stream-edges','finish\\n',{mode:0o600}));
        res.once('close',()=>appendFileSync('../home/stream-edges','close\\n',{mode:0o600}));
      }
      next();}); """+anchor))
    rt.g_im._prepare=prepare

def request(im,token,path,body=None):
    need(im._active and path.startswith(('/runtime/','/api/')),'PRIVATE_HTTP');headers={'X-Company-Id':WS,'Content-Type':'application/json'}
    if token is not None:headers['Authorization']='Bearer '+token
    with closing(HTTPConnection('127.0.0.1',im.port,timeout=6)) as c:
        c.request('GET' if body is None else 'POST',path,body=json.dumps(body).encode() if body is not None else None,headers=headers);r=c.getresponse();raw=r.read(65537);need(len(raw)<=65536,'BOUND_RESPONSE');return r.status,json.loads(raw)

def pair(im,name):
    st,obj=request(im,im.owner,'/api/computers',{});need(st==201,'PAIR_INTENT');st,p=request(im,None,'/api/computers/pair',dict(code=obj['code'],hostName=name,engines=['claude']));need(st==200 and p['companyId']==WS,'PAIR');return im._id(p['computerId']),p['deviceToken']

def read_db(im):
    return im._query("""SELECT json_build_object('employees',(SELECT json_object_agg(id,json_build_object('device',computer_id,'assignment',runtime_assignment_id)) FROM participants WHERE company_id='A' AND kind='agent' AND departed_at IS NULL),'devices',(SELECT json_object_agg(id,revoked_at IS NULL) FROM computers WHERE company_id='A' AND kind<>'cloud'),'messages',(SELECT count(*) FROM messages WHERE company_id='A'),'model_calls',(SELECT count(*) FROM llm_calls),'agent_runs',(SELECT count(*) FROM agent_runs))""")

def main(mode,nonce):
    need(mode=='accept' and re.fullmatch('[0-9a-f]{16}',nonce) and Path('/proc/self/cgroup').read_text().strip()=='0::/system.slice/weyai-tenant-runtime-'+nonce+'.scope','SCOPE');rt.g_im._a02_helpers()._isolated();print('@namespace '+os.readlink('/proc/self/ns/mnt'),flush=True);install_meter();rt.mark('shared_and_destination')
    with TemporaryDirectory(dir='/tmp',prefix='handoff-credential-') as directory,rt.g_im.company() as im:
        tmp=Path(directory);before,dt1=pair(im,'source-'+nonce);after,dt2=pair(im,'dest-'+nonce);need(before!=after,'DISTINCT_TARGETS');first=read_db(im);edgefile=im._directory/'home/stream-edges';need(not edgefile.exists() and set(first['employees'])=={SALE,PEER} and all(p['device']==before for p in first['employees'].values()) and first['devices']=={before:True,after:True},'INITIAL_PLACEMENT');steps=[]
        def roster(label,tok,expected):
            st,rows=request(im,tok,'/api/computers/me/agents');ids=sorted(x['id'] for x in rows) if st==200 else [];need(st==200 and ids==sorted(expected),'ROSTER_'+label.upper());steps.append(dict(label=label,http=st,roster=ids))
        def mint(label,tok,employee,expected):
            start=time.time_ns()//1000000;st,row=request(im,tok,'/api/agents/'+employee+'/runtime-token',{});need(st==expected,'MINT_'+label.upper());steps.append(dict(label=label,http=st));
            if st!=200:need('token' not in row,'DENIED_TOKEN');return None,None
            need(isinstance(row['token'],str) and type(row['expiresInSeconds'])==int and row['expiresInSeconds']>60,'TOKEN_TTL');return row['token'],start+row['expiresInSeconds']*1000-1000
        def member(label,tok,employee,db,expected):
            st,body=request(im,tok,'/runtime/de-group-membership/'+im.group);need(st==expected,'MEMBER_'+label.upper());
            if st==200:need(body==dict(workspace=WS,employee=employee,computer=db['device'],assignment=db['assignment'],group=im.group,member=True),'MEMBER_BINDING')
            else:need(body=={'error':'agent runtime assignment changed or was revoked'},'NOT_PLACEMENT_DENIAL')
            steps.append(dict(label=label,http=st,observed_assignment=db['assignment'] if st==200 else None))
        rt.mark('authorize_source');keys=tmp/'keys';keys.mkdir(mode=0o700);sp.run(['/usr/bin/openssl','genpkey','-algorithm','Ed25519','-out',str(keys/'lease.pem')],check=True,capture_output=True,timeout=4);pub=sp.check_output(['/usr/bin/openssl','pkey','-in',str(keys/'lease.pem'),'-pubout','-outform','DER'],timeout=4)[-32:].hex();store=tmp/'registry';life.init(store);A=dict(tenant=TENANT,employee=SALE,im=SALE,host='old-seat',instance=before);B=dict(tenant=TENANT,employee=SALE,im=SALE,host='new-seat',instance=after)
        def issue(t,ttl):return life.verified(life.control('issue',store,keys,ttl,t),pub,life.lease)
        old=issue(A,8000);roster('source_before',dt1,[SALE,PEER]);roster('dest_before',dt2,[]);sj,expiry=mint('old_sales_minted',dt1,SALE,200);fj,_=mint('old_finance_minted',dt1,PEER,200);old_sales=first['employees'][SALE];finance=first['employees'][PEER];member('old_sales_access',sj,SALE,old_sales,200);member('finance_before',fj,PEER,finance,200)
        rt.mark('hold_live_stream');conn=HTTPConnection('127.0.0.1',im.port,timeout=38)
        try:
            conn.request('GET','/runtime/wake-stream',headers={'X-Company-Id':WS,'Authorization':'Bearer '+sj});stream=conn.getresponse();need(stream.status==200 and stream.getheader('content-type','').startswith('text/event-stream'),'STREAM_HTTP');need(stream.readline(256).strip()==b'event: ready','READY_EVENT');raw=stream.readline(1024);need(raw.startswith(b'data: ') and json.loads(raw[6:])['agentId']==SALE and stream.readline(8).strip()==b'','READY_ID');need(edgefile.read_text().splitlines()==['open'],'SERVER_OPEN');
            rt.mark('early_lease_denied');retire=life.verified(life.control('revoke',store,keys,old['generation'],A),pub,life.notice);need(retire['target']==A,'RETIRE_TARGET');
            try:issue(B,90000)
            except life.Denied as refused:early=refused.result
            else:raise ValueError('DUAL_ISSUE')
            need(early['error']=='LEASE_OUTSTANDING' and old['starts_ms']<=early['checked_ms']<old['expires_ms'],'EARLY');mint('dest_early_mint',dt2,SALE,403);need(read_db(im)==first and edgefile.read_text().splitlines()==['open'],'UNCHANGED_EARLY');rt.emit('observation',dict(before=first,early=dict(reason=early['error'],checked_ms=early['checked_ms'],notice_delivered=False,assignment_posts=0,stream_open=True)));
            # Use issuer's actual clock and wait out the outstanding lease. No simulated time advance.
            time.sleep(max(0,(old['expires_ms']-time.time_ns()//1000000+30)/1000));lease2=issue(B,90000);need(lease2['target']==B and old['generation']+1==lease2['generation'] and lease2['starts_ms']>=old['expires_ms'],'NO_OVERLAP');rt.mark('move_one_employee');st,reply=request(im,im.owner,'/api/agents/'+SALE+'/computer',dict(computerId=after,engine='claude'));moved_ms=time.time_ns()//1000000;need(st==200 and reply.get('ok') is True and lease2['starts_ms']<=moved_ms<lease2['expires_ms'],'MOVE');second=read_db(im);new=second['employees'][SALE];need(new['device']==after and new['assignment']!=old_sales['assignment'] and second['employees'][PEER]==finance and second['devices']==first['devices'],'DB_HANDOFF');roster('source_after',dt1,[PEER]);roster('dest_after',dt2,[SALE]);member('old_sales_after',sj,SALE,old_sales,403);mint('source_after_sales_mint',dt1,SALE,403);nj,_=mint('new_sales_mint',dt2,SALE,200);member('new_sales_access',nj,SALE,new,200);member('same_finance_credential',fj,PEER,finance,200);checked_ms=time.time_ns()//1000000;need(checked_ms<expiry,'EXPIRED_FOR_OTHER_REASON');rt.emit('observation',dict(after=second,checks=steps,leases=[old,lease2],issuer_retired_generation=retire['generation'],move_ms=moved_ms,sampled_ms=checked_ms,old_jwt_valid_until_lower_ms=expiry));
            rt.mark('server_ends_prior_subscription');end=CLOCK()+33;unexpected=0
            while CLOCK()<end:
                line=stream.readline(2048)
                if line==b'':break
                need(len(line)<2048,'SSE_BOUNDS');unexpected+=int(line.startswith(b'event:'))
            else:raise ValueError('NO_SERVER_EOF')
            eof_ms=time.time_ns()//1000000;limit=CLOCK()+2
            while CLOCK()<limit and edgefile.read_text().splitlines()!=['open','finish','close']:time.sleep(.01)
            edges=edgefile.read_text().splitlines();need(edges==['open','finish','close'] and stream.isclosed() and unexpected==0 and eof_ms<expiry,'SERVER_CLOSE_REQUIRED');rt.emit('observation',dict(stream=dict(server_edges=edges,sse_ready_employee=SALE,server_eof=True,client_close_before_eof=False,later_events=unexpected,eof_ms=eof_ms,moved_ms=moved_ms)))
        finally:conn.close()
        member('finance_after_stream_eof',fj,PEER,finance,200);member('new_after_stream_eof',nj,SALE,new,200);final=read_db(im);need(final==second and final['messages']==final['model_calls']==final['agent_runs']==0 and im.view('A-backup',im.dm)==im.sql(im.dm)==[],'FINAL');rt.emit('observation',dict(final=final,checks=steps,room=im.group,dm=im.dm,shared_device=before,destination=after));
    need(not tmp.exists(),'TEST_FILES_REMAIN');rt.mark('private_state_removed');rt.emit('result',dict(status='PASS',handoffs=1,early_handoffs=0,employee_moves=1,whole_device_revocations=0,chat_messages=0,model_calls=0,formal_release=False))
if __name__=='__main__':
    try:main(*sys.argv[1:])
    except Exception as e:rt.emit('error',dict(stage=rt.phase,code=rt.safe_code(e),sites=[f'{Path(f.filename).name}:{f.lineno}' for f in traceback.extract_tb(e.__traceback__)[-4:]]));sys.exit(2)
