"""Single employee inference for an authorized owner; no new filesystem or command tools."""
import json,re,threading
import sales_model as base
MODEL,PIN,serve,local=base.MODEL,base.PIN,base.serve,base.local

class Mailbox(base.Mailbox):
    def __init__(self,online=False):
        super().__init__()
        self.online=online
        if online:self.wait_seconds=28
        self.sealed=False
    def seal(self):
        with self.lock:
            self.sealed=True
            self.origins.clear()
            self.last=None
            # Do not awaken the worker into its 'model failed' reply path while stopping it.
    def admit(self,mid,text):
        with self.lock:
            base.need(not self.sealed,'DEPARTURE_FENCED')
            super().admit(mid,text)
    def take(self):
        with self.lock:
            if self.sealed:return {'work':None}
            result=super().take()
            if self.online and result['work']:
                result['work']['origin']=self.calls[-1]
            return result
    def finish(self,q):
        with self.lock:
            if self.sealed:return {'recorded':False}
            return super().finish(q)
    def publish(self,body):
        with self.lock:
            if self.sealed:
                self.lock.wait(timeout=15)
                raise ValueError('DEPARTURE_FENCED')
            return super().publish(body)


def literal_name(text):
    if not re.search('宣传语|广告语|标语|口号',text) or not re.search('保留完整产品名|产品名原样保留|产品名保持不变',text):return None
    spans=re.findall(r'[「“《]([^「」“”《》\r\n]{1,64})[」”》]',text)
    return spans[0] if len(spans)==1 and re.fullmatch(r'[\w .+·-]+',spans[0]) else None


def read_copy(raw,name):
    row=json.loads(raw)
    if type(row) is not dict or set(row)!={'name','copy'} or row['name']!=name or type(row['copy']) is not str:
        raise ValueError('MODEL_NAME_MISMATCH')
    slogan=row['copy'].strip()
    if not slogan or slogan==name:raise ValueError('EMPTY_COPY')
    return slogan if name in slogan else row['name']+'，'+slogan


def infer(engine,messages):
    # Do not turn unrelated requests for drafts, translations or summaries into a data lookup.
    if messages[-1]['role']=='tool':return engine.infer(messages)
    text=messages[-1]['content']
    if re.search('销售额|净额|退款|销售汇总|周报|本周销售|这周销售|按区域|按地区|分区|各区域|销售数据|业绩',text):
        return engine.infer(messages)
    name=literal_name(text)
    if name:
        # Constrain the literal, not the creative text; never resend a turn on invalid output.
        schema={'type':'object','properties':{'name':{'type':'string','enum':[name]},'copy':{'type':'string'}},
                'required':['name','copy'],'additionalProperties':False}
        rows=[*messages[:-1],dict(role='user',content=text+'\n以 JSON 回答。name 字段逐字保留产品名，copy 字段只写紧接产品名之后的原创宣传语，不重复产品名。')]
        return {'text':read_copy(engine.chat(rows,schema),name)}
    return {'text':engine.chat(messages)}
