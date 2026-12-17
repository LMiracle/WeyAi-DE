"""Windows operator entry. One local seat, explicit graceful shutdown only."""
from contextlib import ExitStack
import msvcrt
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import webbrowser

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from installed import Installed,ROOT
from directory_store import Directory,require
from resident_capability import validate
from control import Admin


class Session:
    def __init__(self,folder):
        self.folder=Path(folder).absolute()
        self.stack=ExitStack()
        self.host=None
        self.admin=Admin(self.dispatch)

    def __enter__(self):
        try:
            self.folder.mkdir(parents=True,exist_ok=True)
            require(self.folder.resolve()==self.folder,'STATE_PATH')
            lock=self.stack.enter_context((self.folder/'session.lock').open('a+b'))
            lock.seek(0)
            try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
            except OSError:raise ValueError('SESSION_BUSY') from None
            db=self.folder/'directory.sqlite'
            key=self.folder/'instance'
            if not db.exists():
                require(not key.exists() and not (self.folder/'seat.sqlite').exists(),'RESTORE_REQUIRED')
            else:require(db.is_file() and db.stat().st_size>0,'RESTORE_REQUIRED')
            self.directory=Directory(db,self.execute,validate)
            r=self.directory.record()
            require(not r['pending'],'RESTORE_REQUIRED')
            if r['status']=='paused':
                require(key.is_file() and (self.folder/'handoff.json').is_file(),'RESTORE_REQUIRED')
            elif r['status']=='running':
                nonce=key.read_text(encoding='ascii')
                require((self.folder/'handoff.json').is_file(),'RESTORE_REQUIRED')
                self.host=self.stack.enter_context(Installed(self.folder,nonce,boot='recover'))
                self.host.restore(r)
            elif r['status']=='draft':require(not key.exists(),'RESTORE_REQUIRED')
            else:require(r['status']=='retired','RESTORE_REQUIRED')
            return self
        except BaseException:
            self.stack.close()
            raise

    def execute(self,op,r):
        if op=='onboard':
            require(self.host is None,'ALREADY_INSTALLED')
            nonce=secrets.token_hex(8)
            # Exclusive creation; never adopt a directory left by another run.
            subprocess.run(['wsl.exe','-d','Ubuntu-22.04','-u','root','--exec','/bin/bash','-ec',
                'umask 077; b=/var/lib/weyai-resident; mkdir -p "$b"; [[ $(realpath "$b") = "$b" && $(stat -c %u:%g:%a "$b") = 0:0:700 ]] && mkdir "$b/$1"',
                'create',nonce],check=True,timeout=25,stdin=subprocess.DEVNULL)
            with (self.folder/'instance').open('x',encoding='ascii') as stream:
                stream.write(nonce);stream.flush();os.fsync(stream.fileno())
            self.host=self.stack.enter_context(Installed(self.folder,nonce,boot='first'))
        if self.host is None and r['status']=='paused' and op=='state':
            return dict(status='paused',digest=r['digest'],device=r['device'])
        if self.host is None and op=='resume':
            nonce=(self.folder/'instance').read_text(encoding='ascii')
            self.host=self.stack.enter_context(Installed(self.folder,nonce,boot='recover'))
            self.host.restore(r)
            self.host.receipt=r['pending']
            return self.host.execute('state',r)
        if self.host is None:raise ValueError('RESTORE_REQUIRED')
        return self.host.execute(op,r)

    def dispatch(self,op,body):
        if op in ('retire','chat') and self.host is None and self.directory.record()['status']=='paused':
            raise ValueError('RESUME_REQUIRED')
        if op=='onboard':
            body=dict(body);allow=body.pop('shareProfile',False)
            current=self.directory.record()
            require(body.get('revision')==current['revision'],'STALE_REVISION')
            if current['profile']['model']=='online':require(allow is True,'PROFILE_CONSENT')
            from employee_identity import system
            from agent_loop import POLICY
            require(len(system(current['profile'],POLICY).encode())<=8192,'PROFILE_TOO_LARGE')
        return self.directory(op,body)

    def start_admin(self):
        return self.admin.start()

    def __exit__(self,kind,*args):
        try:
            self.admin.stop()
            if self.host and self.host.state in ('running','paused'):
                self.host.checkpoint()
        finally:
            self.stack.close()
        if self.host:require(self.host.rec.get('private_exit')==0,'SHUTDOWN_UNKNOWN')


def main():
    print('WeyAi-DE v1.2 · 本机试用 | 授权 25 分钟，恢复不续期。请使用 0 保存退出，不要直接关闭窗口。')
    print('在线模式可能计费；仅在确认授权后选择在线模型。')
    with Session(ROOT/'.de-local/resident') as app:
        if app.directory.record()['status']=='retired':
            print('该员工已离职，不再启动。');return
        webbrowser.open(app.start_admin())
        while True:
            command=input('1 打开管理台  2 停止管理台（员工继续运行）  0 保存并退出 > ').strip()
            if command=='1':webbrowser.open(app.start_admin())
            elif command=='2':app.admin.stop()
            elif command=='0':break
    print('服务已停止。')

if __name__=='__main__':
    try:main()
    except Exception as exc:
        code=str(exc) if re.fullmatch('[A-Z0-9_]{2,64}',str(exc)) else type(exc).__name__
        print('操作未确认，请保留原数据并核对：',code)
        sys.exit(2)
