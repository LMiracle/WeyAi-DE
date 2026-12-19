"""Disposable QA container only. Crash at durable migration boundaries."""
import os,runpy,sys
sys.path.insert(0,'/enterprise')
import importlib,urllib.request
Tasks=importlib.import_module('nodetasks20').Tasks
assert os.environ['DE_MIGRATION_MODE']=='isolated-cutover-test'
def once(code):
    try:
        with open('/data/crash-'+str(code),'x'):pass
    except FileExistsError:return
    os._exit(code)
open_url=urllib.request.urlopen
def gated(req,*args,**kw):
    if getattr(req,'full_url','').endswith('/transfer-runtime') and os.path.exists('/data/issued'):
        raise OSError('IM control plane offline after grant')
    return open_url(req,*args,**kw)
setattr(urllib.request,'urlopen',gated)
original=Tasks.takeover
receipt=Tasks._receipt
def takeover(self,r,image,packet):
    if packet:once(81)
    result=original(self,r,image,packet)
    if packet:open('/data/issued','a').close()
    if result:once(83)
    return result
def drop(db,tenant,node,body):
    row=db.execute('SELECT op FROM nodetasks20 WHERE id=?',(body['taskId'],)).fetchone()
    if row and row['op']=='takeover' and body['status']=='running':once(82)
    return receipt(db,tenant,node,body)
Tasks.takeover=takeover
Tasks._receipt=staticmethod(drop)
runpy.run_path('/enterprise/console16.py',run_name='__main__')
