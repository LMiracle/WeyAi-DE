"""One disposable test company pair. Normal credential use only; publish no session or message body."""
from pathlib import Path
from http.client import HTTPConnection
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4
import importlib.util,json,os,re,sys,traceback
HERE=Path(__file__).resolve().parent;QA=HERE.parent
spec=importlib.util.spec_from_file_location('conditional_fixture',QA/'tenant-conditional-commit/native_case.py');prior=importlib.util.module_from_spec(spec);spec.loader.exec_module(prior)
rt=prior.rt;need=rt.need;HIDDEN={'code':'DE_GROUP_NOT_AVAILABLE','error':'group not available'}

def setup():
    prior.overlay();base=rt.g_im._prepare;foreign={}
    def prepare(helper,folder):
        base(helper,folder);p=folder/'resident.sh';s=p.read_text();key='stage=postgres\n';need(s.count(key)==1,'SCOPE_PATCH');p.write_text(s.replace(key,'(cd "$M/test"; git apply --check "$project/de-im/patches/employee-group-write-scope.patch"; git apply "$project/de-im/patches/employee-group-write-scope.patch")\n'+key));p=folder/'host.fixture';s=p.read_text();key='  const app=express();';need(s.count(key)==1,'B_FIXTURE');s=s.replace(key,"""  await seedCompanyWithAgent({companyId:'B',agentId:'B-sales',agentEmail:'b-employee@test.invalid'})
  await seedUserMembership('B-reader','B',{displayName:'B reader',email:'b-reader@test.invalid'});
  await pool.query("UPDATE company_members SET role='member' WHERE company_id='B' AND user_id='B-reader'");
  await pool.query("UPDATE participants SET role='member' WHERE company_id='B' AND id='B-reader'");
  await pool.query("UPDATE companies SET starter_seeded_at=now(),starter_dms_seeded_at=now(),all_hands_seeded_at=now() WHERE id='B'");
  const bsession=(await createSession('B-reader',{})).token;
"""+key);key='{port:a.port, sessions}';need(s.count(key)==1,'B_READY');p.write_text(s.replace(key,'{port:a.port, sessions, bsession}'));startup=helper._startup
        def take(proc,channel):
            v=startup(proc,channel);foreign['token']=v.pop('bsession');return v
        helper._startup=take
    rt.g_im._prepare=prepare;return foreign

def http(im,org,token,path,body=None):
    need(im._active and org in ('A','B') and path.startswith(('/runtime/','/api/')) and isinstance(token,str) and token,'FIXTURE_HTTP');headers={'X-Company-Id':org,'Authorization':'Bearer '+token,'Content-Type':'application/json'}
    with closing(HTTPConnection('127.0.0.1',im.port,timeout=12)) as c:
        c.request('GET' if body is None else 'POST',path,None if body is None else json.dumps(body).encode(),headers);r=c.getresponse();b=r.read(65537);need(len(b)<=65536,'BODY_LIMIT');return r.status,json.loads(b),r.getheader('Cache-Control')

def ok(im,org,token,path,body=None,status=200):
    st,v,_=http(im,org,token,path,body);need(st==status,'HTTP_'+str(st));return v

def db(im,org,room):
    return im._query("""SELECT json_build_object('next',k.next_sequence,'msg',mc.revision,'roster',rc.revision,'title',g.title,'org',g.company_id,
      'employee_present',EXISTS(SELECT 1 FROM conversation_members WHERE company_id=g.company_id AND conversation_id=g.id AND participant_id='A-sales'),
      'messages',(SELECT count(*) FROM messages WHERE conversation_id=g.id AND company_id=g.company_id),
      'a_sales_posts',(SELECT count(*) FROM messages WHERE conversation_id=g.id AND company_id=g.company_id AND author_id='A-sales'),
      'events',(SELECT count(*) FROM realtime_outbox WHERE payload->>'type'='message.new' AND payload->>'conversationId'=g.id))
      FROM conversations g JOIN conversation_counters k ON k.conversation_id=g.id JOIN de_group_clock mc ON mc.company_id=g.company_id AND mc.conversation_id=g.id JOIN de_group_roster_clock rc ON rc.company_id=g.company_id AND rc.conversation_id=g.id WHERE g.id=:'room' AND g.company_id=:'org'""",room=room,org=org)

def main(mode,nonce):
    need(mode=='accept' and re.fullmatch('[a-f0-9]{16}',nonce) and Path('/proc/self/cgroup').read_text().strip()=='0::/system.slice/weyai-tenant-runtime-'+nonce+'.scope','SCOPE_REQUIRED');rt.seats.preflight();print('@namespace '+os.readlink('/proc/self/ns/mnt'),flush=True);foreign=setup();rt.mark('two_companies')
    with rt.native_company() as im:
        secret=foreign.pop('token');me=ok(im,'B',secret,'/api/auth/me');need(me['user']['id']=='B-reader' and [(x['id'],x['role']) for x in me['companies']]==[('B','member')],'B_REAL_MEMBER');a=im.group;b=im._id(ok(im,'B',secret,'/api/conversations',{'title':'G01 synthetic group','members':['B-sales']},201)['id']);need(a!=b,'ROOM_BINDINGS');
        ar=im.post('A-backup',a,'销售，请核对本企业测试项');br=im._id(ok(im,'B',secret,'/api/conversations/'+b+'/messages',{'body':'企业乙内部校验文本','clientId':'scope-'+nonce},202)['id']);need(ar!=br,'ROOTS');
        def bview():return ok(im,'B',secret,'/api/conversations/'+b+'/messages?limit=5')
        bh=bview();need(len(bh)==1 and bh[0]['id']==br and bh[0]['authorId']=='B-reader','B_VISIBLE');ah=im.view('A-backup',a);need(ah==im.sql(a) and len(ah)==1 and ah[0]['id']==ar,'A_VISIBLE');ba,bb=db(im,'A',a),db(im,'B',b);need(ba['title']==bb['title'] and ba['org']=='A' and bb['org']=='B' and ba['employee_present'] and not bb['employee_present'],'TENANTS');
        dev,dt=rt.w.enrolled(im,dict(tenant='A',employee='A-sales',host=rt.HOST));roster=ok(im,'A',dt,'/api/computers/me/agents');need([v['id'] for v in roster]==['A-sales'],'EMPLOYEE_ONLY');jwt=ok(im,'A',dt,'/api/agents/A-sales/runtime-token',{})['token'];need(jwt and jwt!=dt,'PINNED');p='/runtime/de-group-reply';base=ok(im,'A',jwt,'/runtime/de-group-events-v2/'+a+'/0');need(base['message']['id']==ar and base['basis']['clock']==ba['msg'] and base['basis']['roster']==ba['roster'],'ORIGINAL_READ');
        def body(room,mid,v,text):return dict(room=room,root=mid,sequence=1,messageVersion=v['msg'],memberVersion=v['roster'],text=text)
        rt.mark('legacy_when_member');st,res,_=http(im,'A',jwt,'/runtime/cli',dict(argv=['reply',a,'兼容端测试','--quote',ar,'--de-cursor',ba['msg']]));need(st==200 and res['ok'] is False and res['text']=='DE_GROUP_BASELINE_REQUIRED' and res['exitCode']==2 and res['sideEffects']==[] and db(im,'A',a)==ba,'LEGACY_BLOCKED');rt.emit('observation',dict(legacy=dict(http=st,reason=res['text'],room=a,root=ar,unchanged=True)))
        rt.mark('inflight_removal');req=body(a,ar,ba,'在途口径测试');
        with ThreadPoolExecutor(max_workers=1) as pool:
            with prior.counter_barrier(im,a,nonce) as pid:
                future=pool.submit(http,im,'A',jwt,p,req);prior.waits_on_counter(im,pid);prior.fixture.fixture_write(im,nonce,'remove_self',ar);removed=db(im,'A',a);need(removed==ba|{'roster':removed['roster'],'employee_present':False} and removed['roster']!=ba['roster'],'ONLY_MEMBERSHIP_CHANGED')
            st,res,_=future.result(timeout=12)
        need(st==200 and res==dict(ok=False,exitCode=2,text='DE_GROUP_ROSTER_CHANGED',sideEffects=[]) and db(im,'A',a)==removed,'INFLIGHT_DENIED');rt.emit('observation',dict(inflight=dict(http=st,reason=res['text'],counter_lock_observed=True,room=a,root=ar,membership_changed=True,unchanged_after=True)))
        rt.mark('hidden_groups');unknown='g-'+nonce;need(im._query("SELECT to_json(NOT EXISTS(SELECT 1 FROM conversations WHERE id=:'r'))",r=unknown),'UNKNOWN_CONTROL');hidden=[]
        # Use DBA-known current versions on both existing rooms to exclude stale draft as the reason for denial.
        for name,request in [('removed',body(a,ar,removed,'移除后独立提交')),('foreign',body(b,br,bb,'另一企业可见性对照')),('absent',body(unknown,ar,ba,'不存在群的对照'))]:
            st,v,cache=http(im,'A',jwt,p,request);need(st==404 and v==HIDDEN and cache=='no-store','EXPECTED_HIDDEN_'+name);hidden.append(dict(case=name,http=st,response=v,cache=cache))
        need(db(im,'B',b)==bb and db(im,'A',a)==removed and im.sql(a)==ah==im.view('A-backup',a) and bview()==bh,'HISTORY_OR_STATE_CHANGED');rt.emit('observation',dict(matrix=dict(rooms={'A':a,'B':b},roots={'A':ar,'B':br},same_display_name=True,read_as_members=True,absent_verified=True,denials=hidden,before_A=ba,after_A=removed,before_B=bb,after_B=db(im,'B',b),history_equal=True)));del jwt,dt,secret
    rt.mark('private_state_removed');rt.emit('result',dict(status='PASS',fixture_posts=2,existing_member_legacy=1,transactional_removal=1,hidden_denials=3,employee_posts=0,model_calls=0,tools=0,formal_release=False))
if __name__=='__main__':
    try:main(*sys.argv[1:])
    except Exception as exc:rt.emit('error',dict(stage=rt.phase,code=rt.safe_code(exc),sites=[f'{Path(f.filename).name}:{f.lineno}' for f in traceback.extract_tb(exc.__traceback__)[-4:]]));sys.exit(2)
