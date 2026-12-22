"""Disposable QA: interrupt a real signed transfer after one complete block."""
import sys,runpy,importlib
sys.path.insert(0,'/enterprise')
Tasks=importlib.import_module('nodetasks20').Tasks
original=Tasks._image
def interrupted(db,node,body):
    data=original(db,node,body)
    with open('/data/image51-attempts','a') as log:print(body['index'],file=log)
    if body['index']==1:raise ConnectionResetError('QA interrupted image stream')
    return data
Tasks._image=staticmethod(interrupted)
runpy.run_path('/enterprise/console16.py',run_name='__main__')
