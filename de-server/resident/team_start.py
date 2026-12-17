"""Windows local team pilot, backed by a dedicated WSL resident instance."""
from pathlib import Path
import sys,os,threading,queue,subprocess,secrets,json,re,webbrowser
from contextlib import ExitStack
ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/'de-server/resident'),str(ROOT/'de-server/sales'),str(ROOT/'de-client/resident')]
from control import Admin
import sales_model
WSL=['wsl.exe','-d','Ubuntu-22.04','-u','root','--exec']
BASE='/var/lib/weyai-resident/'
SCRIPT='\nset -Eeuo pipefail\n[[ $$ = 1 && $(id -u) = 0 && $(ip -o link show | wc -l) = 1 ]]\nmount --make-rprivate /\nmount -t tmpfs -o noswap,size=1536m,nodev,nosuid,mode=1777 tmpfs /tmp\nmount -t tmpfs -o noswap,size=1152m,nodev,nosuid,mode=0755 tmpfs /run\ninstall -d -m 700 /run/resident\nmount --bind "$1" /run/resident\nmount -o remount,bind,nosuid,nodev,noexec /run/resident\nip link set lo up\nexport PATH=/root/.nvm/versions/node/v24.14.1/bin:$PATH\nexec /usr/bin/python3 -IB "$2" "$3"\n'
class Team:
    def __init__(self,nonce,count):
        if not re.fullmatch('[a-f0-9]{16}',nonce) or not 1<=count<=3:raise ValueError('TEAM_SCOPE')
        self.nonce=nonce;self.count=count;self.answers=queue.Queue();self.jobs=queue.Queue();self.io=threading.Lock();self.lock=threading.Lock()
    def send(self,data):
        with self.io:
            assert self.proc.stdin is not None
            self.proc.stdin.write(json.dumps(data)+'\n');self.proc.stdin.flush()
    def model(self):
        for req in iter(self.jobs.get,None):
            try:
                if 'web' in req:
                    import public_web
                    op,arg=req['web']
                    if op=='fetch':answer=public_web.fetch(arg)
                    elif op=='search':answer=public_web.search(arg,arg)
                    else:raise ValueError('WEB_SCOPE')
                else:answer=self.engine.chat(req['model'])
            except Exception:answer=None
            self.send(dict(key=req['key'],answer=answer))
    def reader(self):
        try:
            assert self.proc.stdout is not None
            for line in self.proc.stdout:
                data=json.loads(line)
                if 'model' in data or 'web' in data:self.jobs.put(data)
                else:self.answers.put(data)
        finally:self.answers.put(dict(error='TEAM_CLOSED'))
    def __enter__(self):
        self.stack=ExitStack()
        try:
            self.engine=self.stack.enter_context(sales_model.local());self.engine.chat_timeout=42
            path=BASE+self.nonce
            subprocess.run(WSL+['/bin/bash','-ec','test -d /var/lib/weyai-resident || mkdir -m 700 /var/lib/weyai-resident; test -d "$1" || mkdir -m 700 -- "$1"','_',path],check=True)
            args=WSL+['/usr/bin/env','-i','PATH=/usr/sbin:/usr/bin:/sbin:/bin','LANG=C.UTF-8','HOME=/tmp','TMPDIR=/tmp','/usr/bin/unshare','--mount','--propagation','private','--net','--ipc','--pid','--fork','--kill-child','--mount-proc','/bin/bash','-c',SCRIPT,'_',path,'de-server/resident/team_guest.py',str(self.count)]
            self.proc=subprocess.Popen(args,cwd=ROOT,stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,encoding='utf8')
            for fn in (self.reader,self.model):threading.Thread(target=fn,daemon=True).start()
            if not self.answers.get(timeout=115).get('ready'):raise RuntimeError('TEAM_BOOT')
            return self
        except BaseException:
            if hasattr(self,'proc'):
                self.jobs.put(None);self.proc.stdin.close();self.proc.wait(timeout=35);self.proc.stdout.close()
            self.stack.close();raise
    def member(self,op,body):
        if op not in ('roster','history','send','download'):raise ValueError('MEMBER_SCOPE')
        return self.dispatch(op,body)
    def dispatch(self,op,body):
        with self.lock:
            self.send(dict(op=op,body=body));data=self.answers.get(timeout=215)
            if 'error' in data:raise ValueError(data['error'])
            return data['result']
    def __exit__(self,*args):
        try:
            self.send({});ack=self.answers.get(timeout=110)
            if self.proc.wait(timeout=30)!=0 or not ack.get('stopped'):raise RuntimeError('SHUTDOWN_UNKNOWN')
        finally:
            self.jobs.put(None);self.proc.stdin.close();self.proc.stdout.close();self.stack.close()

def main():
    folder=ROOT/'.de-local'/'team';folder.mkdir(parents=True,exist_ok=True);config=folder/'instance.json'
    if not config.exists():
        count=int(input('本机团队试用，首次创建员工数（1–3）：'))
        if not 1<=count<=3:raise ValueError('TEAM_SIZE')
        with config.open('x') as f:json.dump([secrets.token_hex(8),count],f)
    with Team(*json.loads(config.read_text())) as team,Admin(team.dispatch,team=True) as admin,Admin(team.member,member=True) as member:
        webbrowser.open(admin.start())
        while True:
            op=input('1 打开管理台  2 停止管理台  3 打开成员聊天  0 保存退出 > ')
            if op=='0':break
            if op=='1':webbrowser.open(admin.start())
            if op=='2':admin.stop()
            if op=='3':webbrowser.open(member.start())
if __name__=='__main__':main()
