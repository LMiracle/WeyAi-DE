"""Disposable company; ordinary member sends, independent admin HTTP control."""
import sys, os, json, tempfile, time, secrets, subprocess
from pathlib import Path
from urllib.parse import urlsplit
from http.client import HTTPConnection
from contextlib import closing
sys.path.insert(0,str(Path(__file__).parent))
from native_group import g, w, names, DEFAULT
from control import Admin
from fleet import Fleet

class Company:
    def __init__(self,im):
        self.im=im;self.group=im.group;self.workspace='A';self.tenant='local-company';self.port=im.port
    def enroll(self,k):
        device,key=w.enrolled(self.im,dict(tenant='A',employee=k,host=k+'-linux'))
        token=w.api(self.port,'/api/agents/'+k+'/runtime-token',key,{})['token']
        assignment=self.im._query("SELECT to_json(runtime_assignment_id) FROM participants WHERE company_id='A' AND id=:'who' AND computer_id=:'device'",who=k,device=device)
        assert assignment
        return dict(computer=device,assignment=assignment,token=token)
    def authorize(self,k,enable):
        h=self.im._helper
        sql=("INSERT INTO de_group_seats VALUES ('A',:'room',:'who')" if enable else
             "DELETE FROM de_group_seats WHERE company_id='A' AND conversation_id=:'room' AND employee=:'who'")
        subprocess.run([*h.AS_POSTGRES,f'{h.PG}/psql','-XAtqw','-h',str(self.im._directory/'s'),'-p','35432','-d','t03_test','-v','ON_ERROR_STOP=1','-v','room='+self.group,'-v','who='+k],input=sql.encode(),env=h.CLEAN_ENV,check=True,timeout=10)
        assert self.im._query("SELECT to_json(count(*)) FROM de_group_seats WHERE company_id='A' AND conversation_id=:'room' AND employee=:'who'",room=self.group,who=k)==int(enable)
    def depart(self,k,binding):
        im=self.im;dev=binding['computer'];history=im.sql(self.group)
        assert im._query("SELECT to_json(count(*)) FROM participants WHERE company_id='A' AND computer_id=:'dev' AND departed_at IS NULL",dev=dev)==1
        assert im._query("SELECT to_json(id) FROM participants WHERE company_id='A' AND computer_id=:'dev' AND runtime_assignment_id=:'aid'",dev=dev,aid=binding['assignment'])==k
        for path in ('computers/'+dev,'agents/'+k):
            _,ack=im._api(g.ADMIN,'/api/'+path,method='DELETE');assert ack['ok']
        assert im._query("SELECT to_json(revoked_at IS NOT NULL) FROM computers WHERE company_id='A' AND id=:'dev'",dev=dev)
        assert im._query("SELECT to_json(departed_at IS NOT NULL) FROM participants WHERE company_id='A' AND id=:'who'",who=k)
        assert history==im.sql(self.group)==im.view('A-peer',self.group)

def relay():
    import socketserver,threading
    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            with lock:
                print(self.rfile.readline(65536).decode().strip(),flush=True)
                self.wfile.write(sys.stdin.buffer.readline(65536))
    lock=threading.Lock()
    server=socketserver.ThreadingUnixStreamServer('/tmp/qa-ollama.sock',Handler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    return server

def run():
    live='--local' in sys.argv
    if live:server=relay()
    with g.company() as im,tempfile.TemporaryDirectory() as tmp:
        profiles={k:DEFAULT|dict(name=v,role='财务' if k=='A-finance' else '销售',limit=100,memory='私有'+v) for k,v in names.items()}
        with Fleet(Path(tmp),Company(im),profiles,entry=Path(__file__).with_name('local_group_employee.py' if live else 'lifecycle_employee.py')) as fleet,Admin(fleet.dispatch) as admin:
            def call(op='state',who=None,expect=200,**kw):
                u=urlsplit(admin.start());headers={'Origin':'http://'+u.netloc,'Authorization':'Bearer '+u.fragment,'Content-Type':'application/json'}
                body=None if not who else json.dumps(dict(employee=who,revision=state[who]['revision'],**kw))
                with closing(HTTPConnection(u.netloc,timeout=40)) as conn:
                    conn.request('POST' if who else 'GET','/'+op,body,headers)
                    resp=conn.getresponse();obj=json.loads(resp.read());assert resp.status==expect,(op,resp.status,obj.get('error'))
                    return obj
            def ask(text,authors):
                mid=im.post('A-backup',im.group,text);until=time.monotonic()+(145 if live else 15)
                while time.monotonic()<until:
                    rows=im.view('A-peer',im.group);answers=[r['author'] for r in rows if r['quote']==mid]
                    if len(answers)>=len(authors):break
                    time.sleep(.15)
                if sorted(answers)!=sorted(authors):print([(k,v['status'],v['used'],v.get('cursor')) for k,v in call().items()],flush=True)
                assert sorted(answers)==sorted(authors),(answers,authors)
                assert im.sql(im.group)==rows
                return mid
            state=call();assert all(s['status']=='draft' for s in state.values())
            for k in names:state=call('onboard',k)
            state=call();pids={k:s['pid'] for k,s in state.items()};assert len(set(pids.values()))==3 and all(pids.values())
            assert len(set(s['computer'] for s in state.values()))==3
            for k in names:
                base=Path(tmp)/k/'employee';assert (base/'profile/MEMORY.md').read_text()==profiles[k]['memory']
                (base/'files/note.txt').write_text(k)
            print('HTTP onboard: three independent devices, pids and profiles',flush=True)
            a,b,d=names
            if live:
                def intro(keys):
                    mid=ask('；'.join('@'+k+' 介绍一下自己' for k in keys),keys)
                    for row in im.sql(im.group):
                        if row['quote']==mid:
                            assert names[row['author']] in row['body'] and '私有' not in row['body']
                intro([a,b,d]);state=call('pause',d);assert state[d]['status']=='paused'
                state=call('resume',d);state=call('restart',d);assert state[d]['used']==1 and state[d]['pid']!=pids[d]
                intro([d]);state=call('retire',d,confirm=True)
                assert not (Path(tmp)/d/'employee').exists() and state[d]['status']=='retired'
                admin.stop();intro([a,b]);state=call()
                for k in (a,b):
                    assert state[k]['pid']==pids[k] and state[k]['used']==2 and (Path(tmp)/k/'employee/files/note.txt').read_text()==k
                assert state[d]['status']=='retired'
                print(json.dumps(dict(verified=sorted(names))),flush=True);return
            ask('@A-sales 请说明交期；@A-finance 请说明回款；@A-sales2 请说明库存',list(names))
            if '--stress' in sys.argv:
                for i in range(8):
                    ask(f'@A-sales 说明交期{i}；@A-finance 说明回款{i}；@A-sales2 说明库存{i}',list(names))
                    print('joint',i+1,flush=True)
                assert all(r['used']==9 for r in call().values())
                return
            state=call('pause',d);assert state[d]['status']=='paused'
            mid=im.post('A-backup',im.group,'@A-sales2 请说明情况')
            ask('@A-finance 请说明本月计划',[b])
            state=call('resume',d);assert state[d]['status']=='running'
            ask('小王，请说明报价',[d]);assert not any(r['quote']==mid for r in im.sql(im.group))
            state=call('restart',d);assert state[d]['pid']!=pids[d] and state[d]['used']==2
            ask('小王，请说明订单状态',[d]);print('pause/resume/restart: counters retained',flush=True)
            call('retire',d,409,confirm=False)
            state=call('retire',d,confirm=True);assert state[d]['status']=='retired' and not (Path(tmp)/d/'employee').exists()
            admin.stop();ask('销售，请说明发货；财务，请说明付款',[a,b]);state=call()
            for k in (a,b):
                assert state[k]['pid']==pids[k] and (Path(tmp)/k/'employee/files/note.txt').read_text()==k
            assert state[d]['status']=='retired'
            print('target departure: device revoked, history retained, siblings replied while admin offline',flush=True)
if __name__=='__main__':run()
