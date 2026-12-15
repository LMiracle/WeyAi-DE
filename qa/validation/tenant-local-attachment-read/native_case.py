"""Validate the patched local byte handler with normal member HTTP and disposable, synthetic files."""
from pathlib import Path
from contextlib import closing
from http.client import HTTPConnection
from base64 import b64encode
from hashlib import sha256
import importlib.util,json,os,re,sys,traceback
HERE=Path(__file__).resolve().parent;QA=HERE.parent
spec=importlib.util.spec_from_file_location('two_orgs',QA/'tenant-group-write-scope/native_case.py');actors=importlib.util.module_from_spec(spec);spec.loader.exec_module(actors)
rt=actors.rt;need=actors.need;ok=actors.ok;deny={'code':'DE_ATTACHMENT_NOT_AVAILABLE'};H=lambda b:sha256(b).hexdigest()

def setup():
    foreign=actors.setup();old=rt.g_im._prepare
    def prepare(helper,folder):
        old(helper,folder);p=folder/'resident.sh';s=p.read_text();a='stage=postgres\n';need(s.count(a)==1,'PATCH_ANCHOR');p.write_text(s.replace(a,'(cd "$M/test"; git apply --check "$project/de-im/patches/member-local-attachment-read.patch"; git apply "$project/de-im/patches/member-local-attachment-read.patch")\ninstall -d -m700 -o nobody -g nogroup "$M/test/server/uploads"\n'+a));p=folder/'host.fixture';s=p.read_text();a='const app=express();';need(s.count(a)==1,'MOUNT_ANCHOR');p.write_text("import {mountLocalChatFiles} from './server/src/attachments/local-chat-access.js'\n"+s.replace(a,a+' mountLocalChatFiles(app);'))
    rt.g_im._prepare=prepare;return foreign

def main(mode,nonce):
    need(mode=='accept' and re.fullmatch('[a-f0-9]{16}',nonce) and Path('/proc/self/cgroup').read_text().strip()=='0::/system.slice/weyai-tenant-runtime-'+nonce+'.scope','SCOPE');rt.seats.preflight();print('@namespace '+os.readlink('/proc/self/ns/mnt'),flush=True);bs=setup();rt.mark('private_local_storage')
    with rt.native_company() as im:
        access={'keeper':('A',im._tokens['A-backup']),'peer':('A',im._tokens['A-peer']),'breader':('B',bs.pop('token'))};a=im.group;dm=im.dm;orgB,bearer=access['breader'];me=ok(im,orgB,bearer,'/api/auth/me');need(me['user']['id']=='B-reader' and [(x['id'],x['role']) for x in me['companies']]==[('B','member')],'B_ROLE');b=im._id(ok(im,orgB,bearer,'/api/conversations',{'title':'G01 synthetic group','members':['B-sales']},201)['id']);need(len({a,b,dm})==3,'DISTINCT_ROOMS');evidence={};fixtures={}
        rt.mark('message_attachment_bindings')
        for label,who,room in [('group','keeper',a),('private','keeper',dm),('foreign','breader',b)]:
            org,tok=access[who];payload=('test fixture '+nonce+' '+label+'\n').encode();upload=ok(im,org,tok,'/api/uploads',dict(name='report.csv',mime='text/csv',dataBase64=b64encode(payload).decode()));k=upload['key'];need(re.fullmatch(r'attachments/[0-9a-f]{32}\.csv',k) and upload['url']=='/uploads/'+k,'LOCAL_KEY');path='/api/conversations/'+room+'/messages';root=im._id(ok(im,org,tok,path,dict(body='test '+label,clientId='r-'+label+nonce),202)['id']);mid=im._id(ok(im,org,tok,path,dict(body='attached '+label,attachment=upload,quotedMessageId=root,clientId='f-'+label+nonce),202)['id']);rows=ok(im,org,tok,path+'?limit=5');need(len(rows)==2 and rows[-1]['id']==mid and rows[-1]['quoted']['id']==root and rows[-1]['attachments'][0]['key']==k,'HISTORY_LINK');sql=im._query("SELECT json_build_object('room',m.conversation_id,'quote',m.quoted_message_id,'key',m.attachments->0->>'key','org',m.company_id,'kind',c.kind,'title',c.title) FROM messages m JOIN conversations c ON c.company_id=m.company_id AND c.id=m.conversation_id WHERE m.company_id=:'org' AND m.id=:'mid'",org=org,mid=mid);need(sql['room']==room and sql['quote']==root and sql['key']==k and sql['kind']==('direct' if label=='private' else 'group'),'DB_LINK');fixtures[label]=(upload,payload);evidence[label]=dict(workspace=org,room=room,root=root,message=mid,sha256=H(payload),key_sha256=H(k.encode()),title=sql['title'],linked_to_root=True)
        need(len({e['root'] for e in evidence.values()})==len({e['key_sha256'] for e in evidence.values()})==3 and evidence['group']['title']==evidence['foreign']['title'],'INDEPENDENT_FILES');rt.emit('observation',dict(fixtures=evidence));checks=[]
        def read(label,who,target,allow,action='bytes'):
            obj,payload=fixtures[target];org,tok=access[who];route=obj['url'];expect=200 if allow else 404
            if action=='refresh':
                st,body,cache=actors.http(im,org,tok,'/api/uploads/refresh-url',dict(url=route));need(st==expect and (body=={'key':obj['key'],'url':route} if allow else body==deny),'REFRESH_'+label);h=None
            else:
                with closing(HTTPConnection('127.0.0.1',im.port,timeout=6)) as conn:
                    conn.request('GET',route,headers={'Authorization':'Bearer '+tok,'X-Company-Id':org});res=conn.getresponse();st=res.status;cache=res.getheader('Cache-Control');body=res.read(2049);need(len(body)<=2048 and st==expect,'GET_'+label+'_'+str(st));
                    if allow:need(body==payload and res.getheader('X-Content-Type-Options')=='nosniff','PAYLOAD_'+label);h=H(body)
                    else:need(json.loads(body)==deny and res.getheader('Content-Disposition') is None,'DENIAL_'+label);h=None
            need(cache=='private, no-store','CACHE_POLICY');checks.append(dict(case=label,reader=who,object=target,op=action,http=st,payload_sha256=h,uniform_hidden=not allow,cache=cache))
        rt.mark('authorized_originals');read('peer_before','peer','group',True);read('private_owner','keeper','private',True);read('b_own','breader','foreign',True);read('in_group_not_in_dm','peer','private',False);read('cross_company','breader','group',False);read('peer_refresh_before','peer','group',True,'refresh');
        rt.mark('current_membership');actors.prior.fixture.fixture_write(im,nonce,'remove_peer');truth=im._query("SELECT json_object_agg(participant_id,true) FROM conversation_members WHERE company_id='A' AND conversation_id=:'r'",r=a);need('A-peer' not in truth and truth.get('A-backup') is True,'REMOVAL');read('same_link_after','peer','group',False);read('same_refresh_after','peer','group',False,'refresh');read('retained_member','keeper','group',True);read('retained_refresh','keeper','group',True,'refresh');read('foreign_refresh','breader','group',False,'refresh');missing='attachments/'+nonce+nonce+'.csv';need(im._query("SELECT to_json(NOT EXISTS(SELECT 1 FROM attachment_grants WHERE storage_key='attachments/'||:'stem'||'.csv'))",stem=nonce+nonce),'MISSING_CONTROL');fixtures['absent']=({'key':missing,'url':'/uploads/'+missing},b'');read('absent_control','peer','absent',False);read('absent_refresh','peer','absent',False,'refresh');rt.emit('observation',dict(reads=checks,removed=True));access.clear()
    rt.mark('private_state_removed');rt.emit('result',dict(status='PASS',uploads=3,human_messages=6,employee_posts=0,tools=0,model_calls=0,formal_release=False))
if __name__=='__main__':
    try:main(*sys.argv[1:])
    except Exception as exc:rt.emit('error',dict(stage=rt.phase,code=rt.safe_code(exc),sites=[f'{Path(f.filename).name}:{f.lineno}' for f in traceback.extract_tb(exc.__traceback__)[-4:]]));sys.exit(2)
