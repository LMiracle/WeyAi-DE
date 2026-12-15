"""Single WSL seat from a publisher's browser action to contact's browser message and independent SQL."""
import hashlib,json,os,re,secrets,subprocess,sys,traceback
from pathlib import Path
HERE=Path(__file__).resolve().parent;sys.path.insert(0,str(HERE));import worker as w
report={};phase='scope'
def mark(s):
    global phase
    phase=s;print('@phase '+s,flush=True)

def main(mode):
    assert __debug__ and mode in ('preflight','accept')
    print('@namespace '+os.readlink('/proc/self/ns/mnt'),flush=True)
    mark('prepare_host');w.preinstall();w.verify_sandbox()
    from playwright.sync_api import sync_playwright
    assert os.access('/opt/google/chrome/chrome',os.X_OK) and os.path.ismount('/tmp') and os.path.ismount('/tmp/a02-project') and all('noswap' in subprocess.check_output(['findmnt','-n','-o','FS-OPTIONS','-T',v],text=True) for v in ('/tmp','/var/lib','/run','/dev/shm'))
    if mode=='preflight':return {'status':'PASS_PREREQUISITES_ONLY','workerNoWorkspace':True,'noDeployment':True,'noMessages':True}
    import publish, im_web
    mark('browser_publish_and_install');digest,body,e=publish.deploy();w.need(e['release']==digest and e['apply_count']==1 and e['cli_version']==body['cli_version'],'CONTROLLER_EVIDENCE');report.update(release=digest,cli_version=e['cli_version'],apply_count=e['apply_count'],target=body['target'],archives={k:body[k] for k in ('runtime_sha256','employee_sha256')})
    w.need(e['denied']=={'wrong_binding':'BINDING','tampered_signature':'SIGNATURE'} and e['installed_digest']==e['approval_digest']==digest,'RELEASE_NEGATIVES');report.update(publish=e,im_build=im_web.ARCHIVE_SHA256,kernel=os.uname().release)
    mark('protect_installed_image');owner=w.publish_snapshot(digest,body);report['approved_contact']=owner
    mark('start_cumora_and_model');a,b=(secrets.randbelow(900)+100 for _ in range(2));question=f'请汇总两笔合成金额：{a}元和{b}元，只返回合计。';answer=f'合计{a+b}元。'
    with im_web.company() as im,w.local_model() as (port,calls):
        mark('pair_one_employee');dev,token=w.enrolled(im,body['target']);w.need(im.rows()==[],'ROOM_NOT_EMPTY');report['computer']=dev
        mark('start_installed_employee')
        with w.resident(im,port,digest,dev,token) as (proc,ready):
            report['worker_generation']=ready['worker'];mark('contact_web_send_and_receive')
            try:view=im.ask(question,answer)
            finally:
                report.update(sql_at_browser_exit=im.rows(),local_requests=len(calls),resident_exit=proc.poll())
            w.need(view['authMeId']==owner and view['quoteJump'] is True and view['chromiumSandbox'] is True,'WEB_IDENTITY_OR_QUOTE');report['web']=view
            mark('read_postgres_and_employee');posted=w.event(proc,'posted',15);origin,reply,room=view['origin'],view['reply'],view['room'];w.need(room==im.room and posted==dict(event='posted',origin=origin,reply=reply,room=room,sdk_exit=0),'UI_SDK_MISMATCH');rows=im.rows();w.need(rows==[dict(id=origin,room=room,author=owner,body=question,quote=None),dict(id=reply,room=room,author=body['target']['employee'],body=answer,quote=origin)],'UI_SQL_MISMATCH');w.need(calls==[{'question':question,'answer':answer}],'MODEL_COUNT');allocation=w.check_origins(room,origin,dev,body['target']);report.update(room=room,origin=origin,reply=reply,question=question,answer=answer,sql_rows=rows,assignment=allocation,sdk_exit=posted['sdk_exit'],model='scripted-loopback',local_requests=len(calls),external_requests=0)
    return dict(status='PASS_WSL_SAME_RELEASE_WEB_DM',host_package=w.DEB_SHA,host_service='preprovisioned; QA launches packaged resident; not a system boot',**report)

if __name__=='__main__':
    try:result=main(sys.argv[1])
    except Exception as exc:
        # Never emit local variables, stdout from child libraries, session data or request bodies.
        tag=str(exc) if type(exc) in (ValueError,RuntimeError,AssertionError) and re.fullmatch(r'(?:[A-Z][A-Z0-9_]{0,90}|A02_[A-Za-z0-9_:-]{1,120})',str(exc)) else type(exc).__name__
        sites=[Path(f.filename).name+':'+str(f.lineno) for f in traceback.extract_tb(exc.__traceback__)[-4:]]
        print('@error '+json.dumps(dict(stage=phase,code=tag,sites=sites,**report),ensure_ascii=True),flush=True);sys.exit(2)
    print('@result '+json.dumps(result,ensure_ascii=True),flush=True)
