"""QA only: lose one response per direction AFTER the server transaction committed."""
import importlib,os,sys,runpy
sys.path.insert(0,'/enterprise')
Tasks=importlib.import_module('nodetasks20').Tasks
migration=importlib.import_module('migration23')
clock=migration.now
# Advance the read-side clock only while the response is lost; do not skew signatures or leases.
setattr(migration,'now',lambda:clock()+(181 if os.path.exists('/data/stalled') else 0))
original=Tasks.receive
def receive(self,path,body,raw,signature):
    result=original(self,path,body,raw,signature)
    if path=='/node/chunk':
        side='up' if body['data'] else 'down'
        with open('/data/'+side,'a') as f:print(body['index'],file=f)
        if body['index']==2:
            try:open('/data/drop-'+side,'x').close()
            except FileExistsError:os.unlink('/data/stalled')
            else:
                open('/data/stalled','w').close()
                raise ConnectionResetError('QA lost response')
    return result
Tasks.receive=receive
runpy.run_path('/enterprise/console16.py',run_name='__main__')
