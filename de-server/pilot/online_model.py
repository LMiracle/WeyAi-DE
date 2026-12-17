"""Trusted Windows host only: bounded text projection; no worker credentials or tools."""
from pathlib import Path
import hashlib, os, queue, re, sys, threading, time
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'demo'))
import live_provider as llm

POLICY=('你是销售数字员工，协助负责人完成自由对话、分析、写作、总结和翻译。'
        '按用户实际要求直接完成，默认简洁中文，控制在约 900 个汉字以内。'
        '你没有客户数据、销售表、文件或命令工具，不虚构业绩、操作或外发；如需资料，请用户提供非敏感摘要。')
LIMIT=4


def config_root(package):
    # Explicit operator path for a standalone extraction. Never walk up for .env.
    configured=os.environ.get('WEY_DE_PROJECT_ROOT')
    if configured:
        root=Path(configured)
        if not root.is_absolute() or root.resolve()!=root:raise ValueError('MODEL_CONFIG')
        return root
    if package.parent.name=='dist' and package.parent.parent.name=='WeyAi-DE':
        return package.parent.parent
    if package.name=='WeyAi-DE':return package
    raise ValueError('MODEL_CONFIG')


def project(messages):
    if not isinstance(messages,list) or not 2<=len(messages)<=10 or len(messages)%2:
        raise ValueError('ONLINE_HISTORY')
    out=[dict(role='system',content=POLICY)]
    for i,msg in enumerate(messages):
        role='system' if not i else ('user' if i%2 else 'assistant')
        if type(msg) is not dict or set(msg)!={'role','content'} or msg['role']!=role:
            raise ValueError('ONLINE_SCOPE')
        if not i:continue
        text=msg['content']
        if not llm._bounded_text(text,4096) or not text.strip() or (role=='user' and len(text)>800):
            raise ValueError('ONLINE_TEXT')
        out.append(dict(role=role,content=text))
    return dict(model=llm._PIN,messages=out,store=False,stream=False,max_tokens=1024)


def sha(text):return hashlib.sha256(text.encode()).hexdigest()


class Online:
    def __init__(self,root,folder=None,*,limit=LIMIT):
        if type(limit)!=int or not 1<=limit<=100:raise ValueError('ONLINE_LIMIT')
        self.limit=limit
        self.path,self._key=llm._config(root)
        self.folder=folder
        self.cancelled=threading.Event();self.lock=threading.Lock();self.active=None
        self.stats=dict(kind='online',host=llm._HOST,name=llm._PIN,limit=self.limit,attempts=[],accepted=0)

    def close(self):
        self.cancelled.set()
        with self.lock:
            if self.active:self.active.cancel()

    def infer(self,job,*,agent=False,employee=None):
        if agent:
            from agent_loop import POLICY as agent_policy
            if employee is not None:
                from employee_identity import system
                agent_policy=system(employee,agent_policy)
            rows=job['messages']
            if rows[0]!=dict(role='system',content=agent_policy) or not llm._bounded_text(rows[1]['content'],800):raise ValueError('ONLINE_SCOPE')
            if any(not llm._bounded_text(m['content'],8192) for m in rows):raise ValueError('ONLINE_TEXT')
            packet=dict(model=llm._PIN,messages=rows,store=False,stream=False,max_tokens=1024)
        else:packet=project(job['messages'])
        origin=job['origin']
        if not re.fullmatch(r'm-[a-zA-Z0-9_-]{1,126}',origin):raise ValueError('ONLINE_ORIGIN')
        wire=llm._encode(packet).encode()
        if self._key.encode() in wire:raise ValueError('ONLINE_SECRET')
        attempts=self.stats['attempts'];rows=packet['messages'][1:]
        entry=dict(origin=origin,question=sha(rows[-1]['content']),history=[sha(m['content']) for m in rows[:-1]])
        cancel=llm._Cancellation()
        with self.lock:
            if self.cancelled.is_set() or self.active:raise ValueError('ONLINE_STOPPED')
            if len(attempts)>=self.limit:raise ValueError('ONLINE_LIMIT')
            if any(x['origin']==origin for x in attempts):raise ValueError('DUPLICATE_ORIGIN')
            # Crash-safe reservation, never reissue a timed out or unconfirmed POST.
            with (self.folder/('attempt-'+str(len(attempts)+1)+'.json')).open('x',encoding='ascii') as f:
                f.write(llm._encode(entry));f.flush();os.fsync(f.fileno())
            attempts.append(entry);self.active=cancel
        start=time.monotonic();deadline=start+22;result=queue.Queue(1)
        def invoke():
            try:
                raw=llm._post(self.path,self._key,wire,deadline,cancel)
                data=llm._response(raw,self._key,None)
                if llm._json(raw,'MODEL_RESPONSE').get('model')!=llm._PIN:raise llm.ProviderError('MODEL_MISMATCH')
                text=data['choices'][0]['message']['content'].strip()
                if (not llm._bounded_text(text,4096) or text.startswith(('\ufeff','--as=')) or text.endswith('\ufeff')
                    or text=='--as' or '\x7f' in text or re.search(r'</?(?:tool_call|function_call)>',text,re.I)):
                    raise llm.ProviderError('MODEL_TEXT')
                result.put((text,None))
            except llm.ProviderError as e:
                status=getattr(e,'http_status',None)
                result.put((None,'MODEL_HTTP_'+str(status) if status else e.code))
            except TimeoutError:result.put((None,'MODEL_TIMEOUT'))
            except Exception:result.put((None,'MODEL_TRANSPORT'))
        try:
            threading.Thread(target=invoke,daemon=True).start()
            while not self.cancelled.is_set():
                left=deadline-time.monotonic()
                if left<=0:raise ValueError('MODEL_TIMEOUT')
                try:text,error=result.get(timeout=min(left,.25))
                except queue.Empty:continue
                if error:raise ValueError(error)
                if self.cancelled.is_set() or time.monotonic()>=deadline:raise ValueError('ONLINE_STOPPED')
                entry['answer']=sha(text);self.stats['accepted']+=1
                return {'text':text}
            raise ValueError('ONLINE_STOPPED')
        finally:
            cancel.cancel();entry['elapsed_ms']=round((time.monotonic()-start)*1000)
            with self.lock:self.active=None
