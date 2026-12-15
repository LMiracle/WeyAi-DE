"""Operator-provisioned loopback adapter. No URL/role/session supplied by the handoff request."""
from contextlib import closing
from http.client import HTTPConnection
import json,re
class HandoffIM:
    def __init__(self,port,workspace,session):
        if type(port) is not int or not 1<=port<=65535 or not isinstance(workspace,str) or not re.fullmatch('[A-Za-z0-9][A-Za-z0-9._:-]{0,95}',workspace) or not isinstance(session,str) or not re.fullmatch('[!-~]{1,8192}',session):raise ValueError('IM_BINDING')
        self.port,self.workspace,self._session=port,workspace,session
    def _request(self,path,body=None):
        with closing(HTTPConnection('127.0.0.1',self.port,timeout=8)) as conn:
            conn.request('GET' if body is None else 'POST',path,None if body is None else json.dumps(body).encode('ascii'),headers={'Authorization':'Bearer '+self._session,'X-Company-Id':self.workspace,'Content-Type':'application/json'});r=conn.getresponse();raw=r.read(8193)
            if r.status!=200 or len(raw)>8192:return None
            return json.loads(raw)
    def placement(self,employee):
        if not isinstance(employee,str) or not re.fullmatch('[A-Za-z0-9][A-Za-z0-9._:-]{0,95}',employee):raise ValueError('EMPLOYEE_ID')
        return self._request('/api/de-handoff-placement/'+employee)
    def submit(self,envelope):
        if envelope['body']['workspace']!=self.workspace:raise ValueError('IM_BINDING')
        return self._request('/api/de-handoffs',envelope)
    def observe(self,op):
        if not isinstance(op,str) or not re.fullmatch('[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}',op):raise ValueError('INTENT_ID')
        return self._request('/api/de-handoffs/'+op)
