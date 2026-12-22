"""QA only: simulate ambiguous snapshot outcome, after actual snapshot, before projection."""
import sys,runpy,importlib
sys.path.insert(0,'/enterprise')
Tasks=importlib.import_module('nodetasks20').Tasks
original=Tasks._receipt
def uncertain(db,tenant,node,body):
    if body['status']=='snapshotted':
        body=dict(body,status='failed',errorCode='RESTORE_FAILED')
    return original(db,tenant,node,body)
Tasks._receipt=staticmethod(uncertain)
runpy.run_path('/enterprise/console16.py',run_name='__main__')
