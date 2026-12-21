"""Disposable integration test only: lose one signed receipt before DB commit."""
import sys,runpy,importlib
sys.path.insert(0,'/enterprise')
Tasks=importlib.import_module('nodetasks20').Tasks
original=Tasks._receipt
def once(db,tenant,node,b):
    if b['status']=='upgraded':
        try:open('/data/upgrade-receipt-lost','x').close()
        except FileExistsError:pass
        else:raise ConnectionResetError('QA receipt interruption')
    return original(db,tenant,node,b)
Tasks._receipt=staticmethod(once)
runpy.run_path('/enterprise/console16.py',run_name='__main__')
