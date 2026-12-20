"""Disposable external identity adapter. Only the two local QA tenants, never real credentials."""
import os,sys,hashlib,base64,hmac,runpy
sys.path.insert(0,'/enterprise')
import im_sso17

def exchange(data):
    assert data['client_id']=='weyai-im-desktop' and data['redirect_uri']==im_sso17.DESKTOP
    challenge=base64.urlsafe_b64encode(hashlib.sha256(data['code_verifier'].encode()).digest()).decode().rstrip('=')
    tenant=os.environ['QA_TENANT']
    assert tenant in ('Alpha','Beta')
    expected=hmac.new(os.environ['QA_KEY'].encode(),(tenant+challenge).encode(),'sha256').hexdigest()
    if not hmac.compare_digest(data['code'],expected):raise ValueError('DENIED')
    return dict(org_id='PeopleQA' if os.getenv('QA_PEOPLE')=='1' else tenant,user_id=tenant if os.getenv('QA_PEOPLE')=='1' else 'qa')

im_sso17.exchange=exchange
runpy.run_path('/enterprise/member16.py',run_name='__main__')
