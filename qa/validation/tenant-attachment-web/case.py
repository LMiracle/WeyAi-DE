from pathlib import Path
from base64 import b64encode
from hashlib import sha256
import importlib.util,json,os,re,select,shutil,subprocess as sp,sys,tempfile,traceback
HERE=Path(__file__).resolve().parent;QA=HERE.parent;ROOT=HERE.parents[2];spec=importlib.util.spec_from_file_location('protected_service',QA/'tenant-local-attachment-read/native_case.py');old=importlib.util.module_from_spec(spec);spec.loader.exec_module(old);rt=old.rt;need=rt.need

def add_member(im,nonce):
    need(im._active and im._directory.parent==Path('/tmp') and im._directory.name.startswith('g01-im-') and Path('/proc/self/cgroup').read_text().strip()=='0::/system.slice/weyai-tenant-runtime-'+nonce+'.scope','TEST_DB');h=im._helper
    q="""BEGIN; SELECT 1 WHERE current_database()='t03_test'; INSERT INTO company_members(company_id,user_id,role) VALUES('B','A-peer','member'); INSERT INTO participants(id,company_id,kind,name,role,initial,avatar_bg,status) VALUES ('A-peer','B','human','A-peer','member','A','#abcdef','avail'); INSERT INTO company_members(company_id,user_id,role) VALUES ('B','test-owner','owner'); COMMIT;""";r=sp.run([*h.AS_POSTGRES,f'{h.PG}/psql','-XAtqw','-h',str(im._directory/'s'),'-p','35432','-d','t03_test','-v','ON_ERROR_STOP=1'],input=q.encode(),capture_output=True,env=h.CLEAN_ENV,timeout=4);need(r.returncode==0 and r.stdout.strip()==b'1','DUAL_MEMBERSHIP')

def main(mode,nonce):
    need(mode=='accept' and re.fullmatch('[a-f0-9]{16}',nonce) and Path('/proc/self/cgroup').read_text().strip()=='0::/system.slice/weyai-tenant-runtime-'+nonce+'.scope','SCOPE');rt.seats.preflight();print('@namespace '+os.readlink('/proc/self/ns/mnt'),flush=True);old.setup();pin=json.loads((HERE/'candidate.json').read_bytes());manifest=json.loads((ROOT/pin['manifest']).read_bytes());arc=ROOT/pin['archive'];need(sha256(arc.read_bytes()).hexdigest()==pin['sha256']==manifest['sha256'],'CANDIDATE_PIN');base=rt.g_im._prepare
    def prepare(helper,folder):
        base(helper,folder);p=folder/'resident.sh';s=p.read_text();a='stage=postgres\n';need(s.count(a)==1,'ASSET_SETUP');p.write_text(s.replace(a,'mkdir "$M/candidate-dist"; tar -xzf "$project/'+pin['archive']+'" -C "$M/candidate-dist"; mv "$M/test/dist" "$M/original-dist"; mv "$M/candidate-dist/dist" "$M/test/dist"\n'+a))
    rt.g_im._prepare=prepare;rt.mark('candidate_native_ui')
    with rt.native_company() as im:
        add_member(im,nonce)
        # Free workspaces must really have a paired non-cloud Computer before Cumora exposes the chat UI.
        for org in ('A','B'):
            who=old.ok(im,org,im.owner,'/api/auth/me');need(any(c['id']==org and c['role']=='owner' for c in who['companies']),'SETUP_OWNER');code=old.ok(im,org,im.owner,'/api/computers',{},201)['code'];paired=old.ok(im,org,im.owner,'/api/computers/pair',{'code':code,'hostName':'t10-fixture-'+org,'engines':['claude']});need(paired['computerId'] and paired['deviceToken'],'FIXTURE_COMPUTER');del paired,code
        path='/api/conversations/'+im.group+'/messages';txt='only-this-group-'+nonce+'\n';digest=sha256(txt.encode()).hexdigest();upload=old.ok(im,'A',im._tokens['A-backup'],'/api/uploads',{'name':'report.csv','mime':'text/csv','dataBase64':b64encode(txt.encode()).decode()});key=upload['key'];need(re.fullmatch(r'attachments/[a-f0-9]{32}\.csv',key),'KEY');mid=im._id(old.ok(im,'A',im._tokens['A-backup'],path,{'body':'查看本组附件','attachment':upload,'clientId':'ui-'+nonce},202)['id']);db=im._query("SELECT json_build_object('room',conversation_id,'key',attachments->0->>'key','org',company_id,'author',author_id) FROM messages WHERE id=:'m'",m=mid);need(db==dict(room=im.group,key=key,org='A',author='A-backup'),'SQL_LINK');rt.emit('observation',dict(fixture=dict(room=im.group,message=mid,sha256=digest,archive=pin['sha256'],single_file=True)));rt.mark('browser_open')
        with tempfile.TemporaryDirectory(dir=im._directory,prefix='ui-worker-') as tmp:
            p=Path(tmp);launcher=p/'browser.sh';launcher.write_bytes((QA/'a02-web/im_start.sh').read_bytes());shutil.copyfile(HERE/'member.py',p/'im_ui_test.py');d=p/'jail';d.mkdir();env=im._helper.CLEAN_ENV
            cmd=['/usr/bin/unshare','--mount','--propagation','private','--pid','--fork','--kill-child','/bin/bash',str(launcher),'browser',str(d)];proc=sp.Popen(cmd,stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.DEVNULL,bufsize=0,env=env)
            try:
                payload=dict(port=im.port,room=im.group,key=key,message=mid,text=txt,sha256=digest,member=im._tokens['A-peer'],assets={('/' if k=='dist/index.html' else '/'+k[5:]):v for k,v in manifest['files'].items() if k.endswith(('.js','index.html'))});proc.stdin.write(json.dumps(payload).encode()+b'\n');proc.stdin.flush()
                def wait(tag):
                    need(select.select([proc.stdout],[],[],60)[0],'BROWSER_WAIT_'+tag);line=proc.stdout.readline(16000);need(len(line)<16000 and line,'BROWSER_EXIT');evt=json.loads(line);a=evt['data'];
                    if evt['event']=='failed':raise ValueError('UI_'+a['stage'].upper()+'_'+a['reason'].upper());
                    need(evt['event']==tag,'ORDER');return a
                first=wait('ready_to_remove');rt.emit('observation',dict(browser_control=first));rt.mark('revoke_open_preview');old.actors.prior.fixture.fixture_write(im,nonce,'remove_peer');need(im._query("SELECT to_json(NOT EXISTS(SELECT 1 FROM conversation_members WHERE company_id='A' AND conversation_id=:'r' AND participant_id='A-peer'))",r=im.group),'REVOKED_SQL');proc.stdin.write(b'removed\n');proc.stdin.close();second=wait('verified');need(proc.wait(12)==0 and first['saved_sha256']==digest and second['denied_downloads']==0 and second['preview_removed'] and second['unexpected_network']==0,'WORKER_VERDICT');rt.emit('observation',dict(browser_final=second));
            finally:
                if proc.poll() is None:proc.terminate();proc.wait(timeout=6)
    rt.mark('private_state_removed');rt.emit('result',dict(status='PASS',uploads=1,human_posts=1,successful_downloads=1,denied_downloads=0,model_calls=0,tools=0,clean=True,formal_release=False))
if __name__=='__main__':
    try:main(*sys.argv[1:])
    except Exception as exc:rt.emit('error',dict(stage=rt.phase,code=rt.safe_code(exc),sites=[f'{Path(f.filename).name}:{f.lineno}' for f in traceback.extract_tb(exc.__traceback__)[-4:]]));sys.exit(2)
