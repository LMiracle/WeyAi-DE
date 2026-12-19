"""QA only: lose the import receipt before its transaction commits."""
import sys,runpy,importlib
sys.path.insert(0,'/enterprise')
Tasks=importlib.import_module('nodetasks20').Tasks
original=Tasks._receipt
def drop(db,tenant,node,body):
    if body['status']=='verified':raise ConnectionResetError('QA lost import receipt')
    return original(db,tenant,node,body)
Tasks._receipt=staticmethod(drop)
runpy.run_path('/enterprise/console16.py',run_name='__main__')
