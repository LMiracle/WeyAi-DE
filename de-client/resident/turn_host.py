"""DE-Client host: consume only guest-admitted DSH jobs, independently of the console."""
from pathlib import Path
import re
import threading
import time
from model_bridge import ModelBridge, require


def code(exc):
    text=str(exc)
    return text if re.fullmatch('[A-Z_0-9]{2,64}',text) else 'MODEL_CHANNEL_ERROR'


class TurnHost:
    def __init__(self,peer,folder,record):
        from employee_identity import open_profile
        from resident_capability import Workspace
        self.pin=record['digest']
        self.profile=p=open_profile(Path(folder).resolve(strict=True),record)
        self.peer=peer
        self.folder=Path(folder).resolve(strict=True)
        self.identity=self.folder.stat()
        self.workspace=Workspace(self.folder/'files')
        self.bridge=ModelBridge(self.folder,record['digest'],p['model'])
        self.bridge.employee=self.profile
        self.stop=threading.Event()
        self.lock=threading.Lock()
        self.generation=0
        self.until=0
        self.thread=threading.Thread(target=self._pump,name='employee-model',daemon=True)
        self.last_error=None
        self.last_tool=None

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self,*args):
        self.stop.set()
        self.pause()
        self.thread.join(85)
        require(not self.thread.is_alive(),'MODEL_STOP_PENDING')
        self.bridge.close()

    def remove_workspace(self):
        from contextlib import closing
        import sqlite3
        from os.path import samestat
        folder=self.folder
        require(self.bridge.closed and not self.thread.is_alive() and folder.name=='employee'
                and folder.resolve(strict=True)==folder and samestat(folder.stat(),self.identity),'WORKSPACE_BINDING')
        from employee_identity import load
        load(folder,self.pin)
        profile=folder/'profile'
        files=[self.bridge.db,*profile.iterdir()]
        entries=list(self.workspace.entries())
        files.extend(p for p in entries if p.is_file())
        def regular(path):
            require(path.resolve(strict=True)==path and path.is_file() and path.stat().st_nlink==1,'WORKSPACE_FILE')
        regular(self.bridge.db)
        with closing(sqlite3.connect(self.bridge.db.as_uri()+'?mode=ro',uri=True)) as db:
            self.bridge._check(db)
            claims={row[0].replace(':','.') for row in db.execute('SELECT mid FROM claims')}
        dirs=[p for p in entries if p.is_dir()]+[self.workspace.root,profile]
        state=folder/'dsh-state'
        if state.exists():
            require(hasattr(self,'dsh_close') and state.resolve(strict=True)==state and state.is_dir(),'DSH_STATE')
            import os
            def fail(exc):raise exc
            for parent,children,leaves in os.walk(state,topdown=False,onerror=fail):
                path=type(state)(parent)
                require(all(not (path/name).is_symlink() for name in children),'DSH_STATE')
                files.extend(path/name for name in leaves)
                dirs.append(path)
        for path in folder.iterdir():
            if path==state and state in dirs:continue
            if path in files or path in (self.workspace.root,profile):continue
            require(self.profile['model']=='online' and path.name in claims and
                    re.fullmatch('m-[A-Za-z0-9_-]{1,126}(?:[.][1-3])?',path.name) and
                    path.resolve(strict=True)==path and path.is_dir(),'WORKSPACE_ENTRY')
            dirs.append(path)
            for leaf in path.iterdir():
                require(leaf.name=='attempt-1.json','WORKSPACE_ENTRY')
                files.append(leaf)
        for path in files:regular(path)
        for path in reversed(files):path.unlink()
        for path in dirs:path.rmdir()
        folder.rmdir()

    def resume(self,until):
        with self.lock:
            self.generation+=1
            self.until=0
            self.bridge.activate(until)
            self.until=until

    def pause(self):
        with self.lock:
            self.generation+=1
            self.until=0
            self.bridge.pause()
            if hasattr(self,'dsh_close'):self.dsh_close()

    def _check(self,epoch):
        require(epoch==self.generation and self.until and not self.stop.is_set(),'REVOKED')
        require(time.time()<self.until,'EXPIRED')

    def respond(self,job):
        with self.lock:
            epoch=self.generation
            self._check(epoch)
        mid=job['origin']
        rows=job['messages']
        require(type(mid) is str and re.fullmatch('m-[A-Za-z0-9_-]{1,126}',mid),'ORIGIN')
        require(type(rows) is list and 2<=len(rows)<=10 and len(rows)%2==0,'MODEL_MESSAGES')
        for i,row in enumerate(rows):
            role='system' if i==0 else ('user' if i%2 else 'assistant')
            require(type(row) is dict and set(row)=={'role','content'} and row['role']==role
                    and type(row['content']) is str and 0<len(row['content'])<=8192,'MODEL_MESSAGES')
        from agent_loop import run
        if job.get('file_error'):
            self.bridge.audit(mid,-2,'收取附件','failed')
            return {'text':'附件接收失败，未处理：'+job['file_error']}
        from employee_identity import guard,load
        require(load(self.folder,self.pin)==self.profile,'PROFILE_DRIFT')
        result=None
        if ('quote' in job or job.get('files')):
            from file_exchange import Exchange
            try:result=Exchange(self).turn(epoch,job)
            except Exception as exc:
                with self.lock:self._check(epoch)
                self.bridge.audit(mid,-3,'处理附件','failed')
                return {'text':'文件任务未完成：'+code(exc)}
        answer,tool=result or run(self,epoch,mid,rows)
        if tool not in ('machine','workspace','xlsx'):answer=guard(self.profile,answer)
        require(type(answer) is str and 0<len(answer.encode())<=4096,'MODEL_OUTPUT')
        with self.lock:
            self._check(epoch)
            self.last_tool=tool
        return {'text':answer}

    def _pump(self):
        while not self.stop.wait(.12):
            with self.lock:
                if not self.until:continue
                epoch=self.generation
            try:
                job=self.peer.request({'op':'model_take'},timeout=5).get('work')
                if job is None:continue
                try:
                    with self.lock:self._check(epoch)
                    response=self.respond(job)
                    self.last_error=None
                except Exception as exc:
                    self.last_error=code(exc)
                    response=None
                with self.lock:
                    if epoch!=self.generation or self.stop.is_set() or time.time()>=self.until:
                        response=None
                    self.peer.request(dict(op='model_finish',id=job['id'],answer=response),timeout=6)
            except Exception as exc:
                self.last_error=code(exc)
                self.pause()
                return
