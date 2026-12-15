"""Join T07 SSH installation, real IM and the resident host in one network namespace."""
import http.client,http.server,json,os,pwd,re,secrets,select,shutil,socket,sqlite3,subprocess as sp,sys,threading,time
from pathlib import Path
H=Path(__file__).resolve().parent;R=H.parents[2];sys.path.insert(0,str(H.parent/'ssh-release'));import isolated as ssh
from control import local_api
from ledger import Principal
from ssh_seat import ssh_control
M=Path('/tmp/im');IMAGE=Path('/opt/weyai-de/running');STATE=Path('/var/lib/weyai-de-worker');RUN=Path('/run/weyai-de');SOURCE=Path('/opt/weyai-de/service/resident.py');BOOT=Path('/tmp/resident-boot');WUID=61124

def stage(s):print('stage:'+s,file=sys.stderr,flush=True)
def call_api(port,path,token=None,payload=None,expected=200,method=None):
    c=http.client.HTTPConnection('127.0.0.1',port,timeout=16);h={'x-company-id':'A','Content-Type':'application/json'}
    if token:h['authorization']='Bearer '+token
    try:
        c.request(method or ('GET' if payload is None else 'POST'),path,None if payload is None else json.dumps(payload),h);res=c.getresponse();raw=res.read(1<<20);assert res.status==expected,(path,res.status);return json.loads(raw)
    finally:c.close()
def event(p,name,timeout):
    assert select.select([p.stdout],[],[],timeout)[0],('EVENT_TIMEOUT',name,p.poll());raw=p.stdout.readline(4097);assert 0<len(raw)<=4096,('EVENT_EOF',name,p.poll());v=json.loads(raw);assert v['event']==name,('EVENT',name,v.get('event'),v.get('code'));return v
def start_im():
    M.mkdir(mode=0o755);M.chmod(0o755);s=(R/'qa/spikes/t03-im-bridge/host.ts').read_text(encoding='utf8');a=s.index('    const human=fork(');b=s.index('\n  })',a);s=s[:a]+"    writeSync(Number(process.argv[2]),JSON.stringify({port:a.port,sessions:sessions.map(s=>s.token)})+'\\n')"+s[b:];(M/'host.fixture').write_text(s)
    a,b=socket.socketpair();a.settimeout(115)
    try:
        p=sp.Popen(['/bin/bash',str(H/'im-start.sh'),str(b.fileno())],pass_fds=(b.fileno(),),stdin=sp.DEVNULL,stdout=sp.DEVNULL,stderr=sp.DEVNULL);b.close()
        with a.makefile('rb') as rd:raw=rd.readline(8193)
        assert raw.endswith(b'\n') and len(raw)<=8192,('IM_START',p.poll());v=json.loads(raw);return p,v['port'],v['sessions']
    finally:a.close();b.close()
def management(port,computer):
    vals=json.loads(sys.stdin.readline());peer=ssh.args(port,'host');reg=dict(target=ssh.f.T,binding=peer.binding,**ssh.f.PINS);ctrl=ssh_control(ssh.DATABASE,ssh.FILES,reg,peer,ssh.C/'key',computer=computer);principals={v:Principal(k,'qa-viewer','viewer') for k,v in vals.items()};s=local_api(ctrl,principals.get);print(s.server_port,flush=True);s.serve_forever()

def extension(port,digest,body):
    stage('protected-install-view');current=ssh.S/'current';IMAGE.mkdir();SOURCE.parent.mkdir();SOURCE.parent.chmod(0o755);ssh.copy(R/'de-client/service/resident.py',SOURCE)
    for p in [current,*current.rglob('*')]:
        assert not p.is_symlink();os.chown(p,0,0);p.chmod(0o555 if p.is_dir() or p.name=='deepseek-harness-sdk-runtime-linux-x64' else 0o444)
    sp.run(['mount','--bind',str(current),str(IMAGE)],check=True);sp.run(['mount','-o','remount,bind,ro',str(IMAGE)],check=True);assert os.path.samefile(current/'active',IMAGE/'active')
    for p,mode in [(STATE,0o700),(RUN,0o750)]:p.mkdir();os.chown(p,WUID,65534);p.chmod(mode)
    im=manager=w=None;peer=None;bootport=None;model_inputs=[];tokens={org:secrets.token_urlsafe(30) for org in ('A','B')};rows=[];observations=[];worker_pids=[]
    class Model(http.server.BaseHTTPRequestHandler):
        def log_message(self,*_):pass
        def do_POST(self):
            try:
                assert self.path=='/v1/chat/completions';n=int(self.headers['Content-Length']);assert 0<n<65536;request=json.loads(self.rfile.read(n));assert request['model']=='deployment-chat' and request['stream'] is True and not request.get('tools');users=[m['content'] for m in request['messages'] if m['role']=='user'];texts=[c if isinstance(c,str) else ''.join(x['text'] for x in c) for c in users];matches=[(t,m) for t in texts if (m:=re.fullmatch(r'请汇总两笔合成金额：(\d+)元和(\d+)元，只返回合计。',t))];stage('sdk_user_blocks_'+str(len(users))+'_business_matches_'+str(len(matches)));assert len(matches)==1;txt,m=matches[0];assert txt==question and txt not in model_inputs and len(model_inputs)<2;model_inputs.append(txt);out=f'合计{int(m[1])+int(m[2])}元。';response=''.join('data: '+json.dumps(dict(id='fixture',object='chat.completion.chunk',created=1,model=request['model'],choices=[dict(index=0,delta=delta,finish_reason=stop)]))+'\n\n' for delta,stop in [({'role':'assistant','content':out},None),({},'stop')])+'data: [DONE]\n\n';self.send_response(200);self.send_header('Content-Type','text/event-stream');self.end_headers();self.wfile.write(response.encode())
            except Exception:self.send_error(400)
    def start_worker():
        with BOOT.open('rb') as frame:
            return sp.Popen(['/usr/bin/python3','-IB',str(SOURCE)],stdin=frame,stdout=sp.PIPE,stderr=sp.DEVNULL,cwd=STATE,user=WUID,group=65534,extra_groups=[],env={'PATH':'/usr/bin:/bin','HOME':str(STATE),'LANG':'C.UTF-8'},umask=0o077,bufsize=0)
    def status(phase,ok,gen=None):
        r=call_api(admin,'/v1/employees/A-sales/release/presence',tokens['A']);assert r['release']==digest and r['im_online'] is (True if ok else None),(phase,r);assert not ok or (r['target']==body['target'] and r['computer']==computer and r['worker']==gen);observations.append(dict(phase=phase,**r))
    try:
        stage('im-start');im,im_port,(owner,user,outsider)=start_im();peer=http.server.ThreadingHTTPServer(('127.0.0.1',0),Model);threading.Thread(target=peer.serve_forever,daemon=True).start()
        stage('enroll');code=call_api(im_port,'/api/computers',owner,{},201)['code'];pair=call_api(im_port,'/api/computers/pair',payload={'code':code,'hostName':body['target']['host'],'engines':['claude']});computer=pair['computerId'];assert pair['companyId']=='A' and re.fullmatch(r'comp-[0-9a-f-]+',computer);call_api(im_port,'/api/agents/A-sales/computer',owner,{'computerId':computer,'engine':'claude'});boot=dict(im_base=f'http://127.0.0.1:{im_port}',model_base=f'http://127.0.0.1:{peer.server_port}/v1',computer=computer,release=digest,device_token=pair['deviceToken']);BOOT.write_text(json.dumps(boot)+'\n');BOOT.chmod(0o600)
        manager=sp.Popen(['/usr/bin/python3','-IB',str(Path(__file__).resolve()),'manager',str(port),computer],stdin=sp.PIPE,stdout=sp.PIPE,env={'PATH':'/usr/bin:/bin','LANG':'C.UTF-8'},user=61122,group=65534,extra_groups=[]);manager.stdin.write(json.dumps(tokens).encode()+b'\n');manager.stdin.close();admin=int(manager.stdout.readline());status('before_start',False);call_api(admin,'/v1/employees/A-sales/release/presence',tokens['B'],expected=404)
        c=call_api(im_port,'/api/conversations/direct',user,{'otherId':'A-sales'},201);room=c['id'];path=f'/api/conversations/{room}/messages'
        for i,(x,y) in enumerate([(104,207),(315,409)]):
            stage('worker-start-'+str(i));w=start_worker();ready=event(w,'ready',18);assert ready['computer']==computer;worker_pids.append(w.pid);status('ready_'+str(i),True,ready['worker'])
            stage('dm-'+str(i));question=f'请汇总两笔合成金额：{x}元和{y}元，只返回合计。';mid=call_api(im_port,path,user,{'body':question,'clientId':'resident-'+str(i)+'-'+secrets.token_hex(4)},202)['id'];posted=event(w,'posted',75);assert posted['room']==room and posted['origin']==mid and posted['sdk_exit']==0
            rows += [dict(id=mid,room=room,author='A-requester',body=question,quote=None),dict(id=posted['reply'],room=room,author='A-sales',body=f'合计{x+y}元。',quote=mid)];history=[dict(id=m['id'],room=m['conversationId'],author=m['authorId'],body=m['body'],quote=m.get('quotedMessageId')) for m in call_api(im_port,path,user)];assert history==rows and len(model_inputs)==i+1;call_api(im_port,path,outsider,expected=404)
            if i==0:w.kill();assert w.wait(timeout=5)==-9;w.stdout.close();w=None;status('after_sigkill',False)
        stage('revoke');assert w.poll() is None;call_api(im_port,'/api/computers/'+computer,owner,method='DELETE');status('revoked',False);assert len(model_inputs)==2
        stage('sql');query="select json_build_object('messages',(select json_agg(json_build_object('id',id,'room',conversation_id,'author',author_id,'body',body,'quote',quoted_message_id) order by sequence) from messages where company_id='A'),'runs',(select count(*) from agent_runs),'llm',(select count(*) from llm_calls),'devices',(select count(*) from computers where id='"+computer+"' and company_id='A' and revoked_at is not null));";db=json.loads(sp.check_output(['setpriv','--reuid=postgres','--regid=postgres','--clear-groups','/usr/lib/postgresql/16/bin/psql','-XAtqw','-h',str(M/'s'),'-p','35432','-d','t03_test','-c',query]));assert db==dict(messages=rows,runs=0,llm=0,devices=1)
        with sqlite3.connect((STATE/'origins.sqlite').as_uri()+'?mode=ro',uri=True) as cur:assert [m[0] for m in cur.execute('select id from origin order by rowid')]==[rows[0]['id'],rows[2]['id']]
        assert len(set(worker_pids))==2 and observations[1]['worker']!=observations[3]['worker'];audit=ssh.V.read_text().splitlines();assert audit.count('61121 presence')==len(observations);return {'resident':dict(status='PASS_RESIDENT_PRIVATE_SSH_IM',outcomes=[s['phase'] for s in observations],presence=observations,pids=worker_pids,room=room,sql=db,model='scripted-loopback',local_requests=len(model_inputs),transport=audit,provider_requests=0,worker_restart='QA supervisor, not systemd boot',reader_scope='A-viewer; B-viewer 404')}
    finally:
        if sys.exc_info()[0] and im is not None:
            # Only counts and the public stage. Do not persist HTTP bodies, tokens or environment.
            n=None
            if (STATE/'origins.sqlite').exists():
                with sqlite3.connect((STATE/'origins.sqlite').as_uri()+'?mode=ro',uri=True) as diag:n=diag.execute('select count(*) from origin').fetchone()[0]
            stage('diag_claims_'+str(n)+'_model_'+str(len(model_inputs)))
        if peer:peer.shutdown();peer.server_close()
        for p in (w,manager,im):
            if p and p.poll() is None:p.terminate();p.wait(timeout=8)
if __name__=='__main__':
    if len(sys.argv)>1:management(int(sys.argv[2]),sys.argv[3])
    else:print(json.dumps(ssh.main(extension)))
