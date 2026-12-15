"""Opt-in HTML adapter for the release controller. No new credential or trust source."""
from html import escape
import json
from pathlib import Path
import re
import sqlite3
from contextlib import closing

from control import local_api
from ledger import Refused, key, need

ROUTE = re.compile(r'/admin/employees/([A-Za-z0-9_-]{1,80})/release(?:/(approve|deploy))?')
FILE = Path(__file__).with_name('admin_release.html')
ROLES = {'viewer':'只读成员', 'publisher':'发布者', 'deployer':'部署员'}
FIELDS = {'owner':'负责人','rules':'操作红线','soul':'岗位说明','group':'工作群','host':'配置主机','employee':'员工'}
ERRORS = {'STALE':(409,'发布内容已变化，请重新核对。'), 'NOT_FOUND':(404,'未找到可访问的发布。'), 'UNAUTHENTICATED':(401,'请通过已认证的管理入口访问。'), 'FORBIDDEN':(403,'没有执行此操作的权限。'), 'ORIGIN':(403,'不是本管理页发起的操作。'), 'METHOD':(405,'不支持此操作方式。'), 'INVALID_BODY':(400,'提交内容无效，请重新核对。'), 'NOT_APPROVED':(409,'尚未批准，不能部署。'), 'CONFIG_APPROVAL':(409,'配置与候选不符，不能复核。')}

def config_rows(path, body):
    t = body['target']; scope = (t['tenant'],t['employee']); rev = body['config_revision']
    with closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True)) as db:
        db.execute('BEGIN')
        head = db.execute('select revision,digest from revisions where tenant=? and employee=? order by revision desc limit 1',scope).fetchone()
        approved = db.execute('select snapshot,digest from approved where tenant=? and employee=? and revision=?',(*scope,rev)).fetchone()
        prev = db.execute('select revision,snapshot,digest from revisions where tenant=? and employee=? and revision<? order by revision desc limit 1',(*scope,rev)).fetchone()
    need(approved and head==(rev,body['config_approval']), 'CONFIG_APPROVAL')
    current=json.loads(approved[0]); need(key([1,*scope,rev,current])==approved[1]==body['config_approval'],'CONFIG_APPROVAL')
    previous=json.loads(prev[1]) if prev else {}
    need(not prev or key([1,*scope,prev[0],previous])==prev[2],'CONFIG_APPROVAL')
    return [(label, ('（未设置）' if k not in previous else str(previous[k]))+' → '+str(current.get(k,'（未设置）'))) for k,label in FIELDS.items() if current.get(k)!=previous.get(k)]

def dl(pairs):
    return '<dl>'+''.join('<dt>'+escape(str(k))+'</dt><dd>'+escape(str(v))+'</dd>' for k,v in pairs)+'</dl>'

def review(view,p,page,configuration):
    b=view['release']; t=b['target']; phase=view['deployment']; actor=view['approved_by']; receipt=view['last_receipt']; digest=view['digest']
    state={None:'尚未部署','pending_reconcile':'部署结果待核对','installed_verified':'已核实安装'}.get(phase,'未知状态')
    content='<p class="muted">'+escape(p.actor)+' · '+ROLES[p.role]+'</p><section class="panel"><h2>发布对象</h2>'+dl([('企业 / 员工',t['tenant']+' / '+t['employee']),('登记主机',t['host']),('实例',t['instance']),('配置版本',b['config_revision']),('DSH 版本',b['cli_version']),('模型路由',b['route'])])+'</section>'
    if configuration is not None:
        changes=config_rows(configuration,b)
        content+='<section class="panel"><h2>已批准配置与上一版的差异</h2>'+(dl(changes) if changes else '展示字段没有变化')+'</section>'
    content+='<section class="panel"><h2>审批与部署</h2>'+dl([('发布批准人',actor or '尚未批准'),('部署结果',state),('目标核实版本',receipt['cli_version'] if receipt else '尚无回执'),('IM 在线状态','未经在线核实')])+'<details><summary>查看发布摘要与包标识</summary>'+dl([('候选发布',digest),('目标绑定',b['binding']),('配置审批',b['config_approval']),('运行时包',b['runtime_sha256']),('员工包',b['employee_sha256'])])+'</details></section>'
    action=label=None
    if p.role=='publisher' and not actor: action,label='approve','批准此发布'
    if p.role=='deployer' and actor: action,label='deploy',('部署到登记主机' if not phase else '核对目标安装')
    if action: content+=f'<form method="post" action="{page}/{action}"><input type="hidden" name="digest" value="{escape(digest,quote=True)}"><button>{label}</button></form> '
    return content+f'<a class="link" href="{page}">刷新状态</a>'

def admin_api(control,resolve,configuration=None):
    """Trusted ingress supplies Authorization per request. Only loopback origin is accepted."""
    server=local_api(control,resolve); base=server.RequestHandlerClass
    template=FILE.read_text(encoding='utf8'); before,after=template.split('<!--CONTENT-->')[0],template.split('<!--END-->')[1]
    class Handler(base):
        def html(self,status,body,location=None):
            raw=(before+body+after).encode('utf8'); self.send_response(status)
            for k,v in [('Content-Type','text/html; charset=utf-8'),('Cache-Control','no-store'),('X-Content-Type-Options','nosniff'),('Referrer-Policy','same-origin'),('Content-Security-Policy',"default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"),('Content-Length',str(len(raw)))]:self.send_header(k,v)
            if location:self.send_header('Location',location)
            self.end_headers(); self.wfile.write(raw)
        def admin(self):
            if not self.path.startswith('/admin/'): return super().route()
            page=None
            try:
                match=ROUTE.fullmatch(self.path); need(match,'NOT_FOUND'); emp,op=match.groups(); page='/admin/employees/'+emp+'/release'
                host='127.0.0.1:'+str(self.server.server_port); need(self.headers.get_all('Host')==[host],'ORIGIN')
                need(self.command==('POST' if op else 'GET'),'METHOD'); auth=self.headers.get_all('Authorization',[])
                need(len(auth)==1 and auth[0].startswith('Bearer '),'UNAUTHENTICATED'); p=resolve(auth[0][7:]); need(p is not None,'UNAUTHENTICATED')
                if op:
                    need(self.headers.get_all('Origin')==['http://'+host],'ORIGIN')
                    lengths=self.headers.get_all('Content-Length',[]); need(not self.headers.get_all('Transfer-Encoding') and len(lengths)==1 and re.fullmatch(r'[1-9][0-9]{0,2}',lengths[0]) and int(lengths[0])==71 and self.headers.get_content_type()=='application/x-www-form-urlencoded','INVALID_BODY')
                    m=re.fullmatch(rb'digest=([0-9a-f]{64})',self.rfile.read(71)); need(m,'INVALID_BODY')
                    control.action(p,emp,op,m[1].decode('ascii')); return self.html(303,'',page)
                v=control.action(p,emp,'review',None); return self.html(200,review(v,p,page,configuration))
            except Refused as ex:
                code=str(ex); status,msg=ERRORS.get(code,(409,'操作未获确认。请刷新状态，不要自动重发。')); tag=code if re.fullmatch('[A-Z_]{1,64}',code) else 'RELEASE_ERROR'
            except (OSError,ValueError,KeyError,sqlite3.Error,RuntimeError):status,msg,tag=503,'暂时无法核实，请刷新状态。','UNAVAILABLE'
            self.html(status,'<section class="panel"><h2>'+msg+'</h2><code>'+tag+'</code></section>'+(f'<a class="link" href="{page}">重新核对</a>' if page and status not in (401,404) else ''))
        do_GET=do_POST=admin
    server.RequestHandlerClass=Handler
    return server
