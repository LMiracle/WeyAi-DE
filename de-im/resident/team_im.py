"""Shared Cumora pilot. Keep all credentials on the private resident volume."""
import os,sys,subprocess,secrets,json,re
from pathlib import Path
from contextlib import contextmanager
import resident_im as ri
import g_im as g,worker as w

def setup(original,helper,folder):
    original(helper,folder)
    f=folder/'resident.sh';s=f.read_text();anchor='stage=postgres\n';assert s.count(anchor)==1
    parts=[]
    for name in ('targeted-pair','group-membership-read','group-events-read','group-candidate-basis','dual-version-reply','group-write-scope','team-contribution','resident-siblings'):
        parts.append('(cd "$M/test"; git apply "$project/de-im/patches/employee-'+name+'.patch")')
    for name in ('employee-targeted-pair','group-roster-clock','group-reply-roster-guard','resident-contribution'):
        parts.append('cat "$project/de-im/migrations/'+name+'.sql" >> "$M/test/group-clock.sql"')
    ri._need(s.count('stage=im_host\n')==1,'PAIR_BOOT')
    s=s.replace('stage=im_host\n','stage=im_host\nexport DE_EMPLOYEE_TARGETED_PAIR=1\n')
    f.write_text(s.replace(anchor,'\n'.join(parts)+'\n'+anchor))

class Company:
    def __init__(self,im):
        self.im=im;self.group=im.group;self.workspace='A';self.tenant='local-company';self.port=im.port
        from team_member import Member
        self.member=Member(self)
    def enroll(self,k):
        payload=dict(host=k+'-linux',owner='A-backup',instance='seat-'+k,request_id=secrets.token_hex(16))
        _,receipt=self.im._api(g.ADMIN,'/api/de/employees/'+k+'/pair',method='POST',body=payload,expected=201)
        ri._need([receipt[x] for x in ('companyId','employeeId','ownerId','instance','request_id')]==
                 ['A',k,payload['owner'],payload['instance'],payload['request_id']],'PAIR_RECEIPT')
        device,key=receipt['computerId'],receipt['deviceToken']
        ri._need(self.im._query("SELECT json_agg(id) FROM participants WHERE company_id='A' AND computer_id=:'dev' AND departed_at IS NULL",dev=device)==[k],'PAIR_EXCLUSIVE')
        token=w.api(self.port,'/api/agents/'+k+'/runtime-token',key,{})['token']
        assignment=self.im._query("SELECT to_json(runtime_assignment_id) FROM participants WHERE company_id='A' AND id=:'who' AND computer_id=:'device'",who=k,device=device)
        ri._need(assignment,'ASSIGNMENT')
        if k=='A-sales':room={'id':self.im.dm}
        else:_,room=self.im._api('A-backup','/api/conversations/direct',method='POST',body={'otherId':k},expected=201)
        binding=dict(computer=device,assignment=assignment,token=token,direct=self.im._id(room['id']),device_key=key,filecap=secrets.token_hex(24),kit=secrets.token_hex(8))
        self.member.bind(k,binding);return binding
    def authorize(self,k,enable):
        h=self.im._helper
        sql=("INSERT INTO de_group_seats VALUES ('A',:'room',:'who')" if enable else
             "DELETE FROM de_group_seats WHERE company_id='A' AND conversation_id=:'room' AND employee=:'who'")
        subprocess.run([*h.AS_POSTGRES,f'{h.PG}/psql','-XAtqw','-h',str(self.im._directory/'s'),'-p','35432','-d','t03_test','-v','ON_ERROR_STOP=1','-v','room='+self.group,'-v','who='+k],input=sql.encode(),env=h.CLEAN_ENV,check=True,timeout=10)
        ri._need(self.im._query("SELECT to_json(count(*)) FROM de_group_seats WHERE company_id='A' AND conversation_id=:'room' AND employee=:'who'",room=self.group,who=k)==int(enable),'GRANT_READBACK')
    def depart(self,k,binding):
        self.member.files.pop(k,None)
        im=self.im;dev=binding['computer'];history=im.sql(self.group)
        ri._need(im._query("SELECT to_json(count(*)) FROM participants WHERE company_id='A' AND computer_id=:'dev' AND departed_at IS NULL",dev=dev)==1,'DEVICE_SHARED')
        ri._need(im._query("SELECT to_json(id) FROM participants WHERE company_id='A' AND computer_id=:'dev' AND runtime_assignment_id=:'aid'",dev=dev,aid=binding['assignment'])==k,'ASSIGNMENT_CHANGED')
        for path in ('computers/'+dev,'agents/'+k):
            _,ack=im._api(g.ADMIN,'/api/'+path,method='DELETE');ri._need(ack['ok'],'DEPART_ACK')
        ri._need(im._query("SELECT to_json(revoked_at IS NOT NULL) FROM computers WHERE company_id='A' AND id=:'dev'",dev=dev),'DEVICE_REVOKE')
        ri._need(im._query("SELECT to_json(departed_at IS NOT NULL) FROM participants WHERE company_id='A' AND id=:'who'",who=k),'EMPLOYEE_DEPART')
        ri._need(history==im.sql(self.group)==im.view('A-peer',self.group),'HISTORY_DRIFT')


    def verify(self,k,binding):
        self.member.bind(k,binding)
        binding['token']=w.api(self.port,'/api/agents/'+k+'/runtime-token',binding['device_key'],{})['token']
        ri._need(self.im._query("SELECT to_json(count(*)) FROM participants p JOIN computers d ON d.company_id=p.company_id AND d.id=p.computer_id JOIN de_group_seats s ON s.company_id=p.company_id AND s.employee=p.id WHERE p.company_id='A' AND p.id=:'who' AND p.runtime_assignment_id=:'aid' AND d.id=:'dev' AND d.revoked_at IS NULL AND p.departed_at IS NULL AND s.conversation_id=:'room'",who=k,aid=binding['assignment'],dev=binding['computer'],room=self.group)==1,'TEAM_RESTORE')

@contextmanager
def shared(state,ids):
    ri._scope(state)
    with ri._GUARD,ri._locked(state) as work:
        pg,service,identity=work/'pg',work/'service.secret',work/'team.json'
        prior=ri._read_json(identity,optional=True)
        if prior is None:
            ri._need(set(work.iterdir())=={work/'lock'},'INCOMPLETE_FIRST_BOOT')
            pg.mkdir(mode=0o700);ri._save(service,(secrets.token_hex(32)+'\n'+secrets.token_hex(40)+'\n').encode())
        else:
            ri._need(prior['ids']==list(ids) and pg.resolve()==pg and (pg/'PG_VERSION').read_bytes()==b'16\n' and re.fullmatch(rb'[a-f0-9]{64}\n[a-f0-9]{80}\n',ri._load(service)),'TEAM_STATE')
        ri._need(not os.path.lexists(pg/'postmaster.pid'),'PG_NOT_STOPPED')
        original,base,agents=g._prepare,g._Company,g.AGENTS
        class Shared(base):
            def __init__(self,h,d,port,tokens):
                if prior:
                    ri._need(tokens=={},'RESEED');tokens.update(prior['sessions'])
                super().__init__(h,d,port,tokens)
            def _provision(self):
                if not prior:
                    super()._provision()
                    ri._save_json(identity,dict(ids=list(ids),dm=self.dm,group=self.group,sessions=self._tokens))
                else:
                    self.dm,self.group=prior['dm'],prior['group']
                    for actor in (g.ADMIN,*g.ACTORS):
                        _,auth=self._api(actor,'/api/auth/me');ri._need(auth['user']['id']==actor,'MEMBER_BINDING')
                    ri._need(self.view('A-backup',self.group)==self.sql(self.group),'GROUP_HISTORY')
        with ri._pg_path(pg) as alias:
            def prep(h,d):
                ri._prepare(lambda a,b:setup(original,a,b),h,d,pg_alias=alias,service=service,resume=bool(prior))
            g.AGENTS=tuple(ids);g._Company=Shared;g._prepare=prep
            try:
                with g.company() as im:
                    im.resident_uploads=alias.parent/'uploads'
                    yield Company(im),bool(prior)
            finally:
                g._prepare,g._Company,g.AGENTS=original,base,agents
                ri._need(not os.path.lexists(pg/'postmaster.pid'),'PG_NOT_STOPPED')
