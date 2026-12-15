"""Private single-operator DE-Server workspace launcher (no external services)."""
import argparse,os,sys,webbrowser
from pathlib import Path
HERE=Path(__file__).resolve().parent;sys.path.insert(0,str(HERE))
from employees import Employees
from store import KINDS,Problem
from web import make_server

ACTOR='local-operator'  # authority is ownership of the directory, not a browser parameter

def main():
    ap=argparse.ArgumentParser(description='WeyAi-DE 本机企业工作台');ap.add_argument('--db',type=Path,default=HERE.parents[1]/'.de-local'/'tenant.sqlite');sub=ap.add_subparsers(dest='cmd',required=True)
    s=sub.add_parser('employee-upgrade',help='指定员工的服务包升级；不接受主机、命令、PID 或包路径');s.add_argument('employee');s.add_argument('--port',type=int,required=True);g=s.add_mutually_exclusive_group();g.add_argument('--approve',metavar='DIGEST');g.add_argument('--run',metavar='DIGEST');g.add_argument('--reconcile',metavar='DIGEST')
    s=sub.add_parser('offline-trial',help='查询已登记发布的隔离试运行。默认仅预览；身份凭证通过私有 stdin。');s.add_argument('employee');s.add_argument('--port',type=int,required=True,help='受信的本机发布 API 端口');g=s.add_mutually_exclusive_group();g.add_argument('--approve',metavar='TRIAL_DIGEST');g.add_argument('--run',metavar='TRIAL_DIGEST',help='仅首次试运行；已派发则只读核对，不激活员工');g.add_argument('--reconcile',metavar='TRIAL_DIGEST',help='只按原派发核对目标拒绝回执，绝不发送启动命令')
    s=sub.add_parser('enroll');s.add_argument('org');s.add_argument('name');s.add_argument('workspace');s.add_argument('--admin',default=ACTOR)
    s=sub.add_parser('role');s.add_argument('org');s.add_argument('actor');s.add_argument('value',choices=('admin','viewer','none'))
    s=sub.add_parser('resource');s.add_argument('org');s.add_argument('kind',choices=KINDS);s.add_argument('id');s.add_argument('name');s.add_argument('--disable',action='store_true')
    s=sub.add_parser('status');s.add_argument('org');s.add_argument('value',choices=('enable','disable'))
    for command,help_text in [('register-chat','登记已安装员工的普通成员入口'),('prepare-chat','预登记已授权版本的设备、房间和普通成员入口；不安装、不启动')]:
        s=sub.add_parser(command,help=help_text);s.add_argument('org');s.add_argument('employee');s.add_argument('digest');s.add_argument('computer');s.add_argument('room');s.add_argument('origin')
    s=sub.add_parser('allow-pair',help='为当前已授权版本允许定向配对；不签发设备凭据、不启动');s.add_argument('org');s.add_argument('employee');s.add_argument('digest');s.add_argument('origin')
    s=sub.add_parser('change-member-origin',help='仅更正普通成员浏览器的 Cumora 入口；不改员工连接、不重新部署');s.add_argument('org');s.add_argument('employee');s.add_argument('digest');s.add_argument('computer');s.add_argument('room');s.add_argument('--from-origin',required=True);s.add_argument('--to-origin',required=True)
    s=sub.add_parser('docker-host',help='将本企业已登记主机固定到本机 Docker 引擎');s.add_argument('org');s.add_argument('host');s.add_argument('context',choices=('desktop-linux',));s.add_argument('engine_id')
    s=sub.add_parser('docker-seat-info',help='输出准备私有引导卷所需的目标、版本和公钥；不访问 Docker');s.add_argument('org');s.add_argument('employee');s.add_argument('digest')
    s=sub.add_parser('authorize-docker',help='批准本版员工的镜像、独占中继及私有引导卷，不启动');s.add_argument('org');s.add_argument('employee');s.add_argument('digest');s.add_argument('image_id');s.add_argument('relay_id');s.add_argument('boot_volume');s.add_argument('--pair-volume',help='仅未配对模式：经目标端预置的专属配对授权卷名称，不是凭据')
    s=sub.add_parser('seal-group-route',help='仅向独占新文件输出单员工签名群配置；stdin 为受信的 binding 和 approval，不安装或启动');s.add_argument('org');s.add_argument('employee');s.add_argument('output',type=Path)
    s=sub.add_parser('authorize-profile',help='在本机 WSL 登记当前冻结版本；不安装、不启动员工');s.add_argument('org');s.add_argument('employee');s.add_argument('digest');s.add_argument('--wsl-user',required=True)
    s=sub.add_parser('inspect-docker-departure',help='只读核对已安装的 Docker 员工与实际容器；不办理离职');s.add_argument('org');s.add_argument('employee')
    s=sub.add_parser('serve');s.add_argument('--handoff-fd',type=int,help='Linux 受信宿主管道：单员工换机绑定，仅限本机，不接收浏览器凭据');s.add_argument('--session-pipe',action='store_true',help='只向受信本机操作者管道交付一次性管理入口，不自动打开系统浏览器');s.add_argument('--membership-fd',type=int,help='Linux 受信宿主继承的单席位 Unix 已连接描述符；须配 --membership-binding-stdin');s.add_argument('--membership-binding-stdin',action='store_true');s.add_argument('--port',type=int,default=18489);s.add_argument('--open',action='store_true');s=sub.add_parser('sample');args=ap.parse_args();os.umask(0o077)
    if args.cmd in ('offline-trial','employee-upgrade'):
        from release_trial_client import execute
        execute(args);return  # no workspace initialization, IM activation or network discovery
    if args.cmd=='inspect-docker-departure':
        import json
        from docker_departure_snapshot import inspect
        print(json.dumps(inspect(args.db,ACTOR,args.org,args.employee),ensure_ascii=False));return
    store=Employees(args.db)
    if args.cmd=='enroll':store.provision(args.org,args.name,args.workspace,args.admin)
    elif args.cmd=='role':store.grant(args.org,args.actor,args.value)
    elif args.cmd=='resource':store.resource(args.org,args.kind,args.id,args.name,not args.disable)
    elif args.cmd=='status':store.enable(args.org,args.value=='enable')
    elif args.cmd in ('register-chat','prepare-chat'):
        from tenant_delivery import Delivery
        from runtime_gate import RuntimeGate
        gate=RuntimeGate(Delivery(store));register=gate.prepare if args.cmd=='prepare-chat' else gate.register
        register(ACTOR,args.org,args.employee,args.digest,args.computer,args.room,args.origin)
        print('已登记本版设备和负责人私聊。未发出启用请求；核验实际心跳前不会开放聊天。')
    elif args.cmd=='allow-pair':
        from tenant_delivery import Delivery
        from runtime_gate import RuntimeGate
        RuntimeGate(Delivery(store)).pairing.allow(ACTOR,args.org,args.employee,args.digest,args.origin)
        print('本版已允许定向配对；尚未创建设备、绑定房间或启动员工。')
    elif args.cmd=='change-member-origin':
        from tenant_delivery import Delivery
        from runtime_gate import RuntimeGate
        origin=RuntimeGate(Delivery(store)).change_member_origin(ACTOR,args.org,args.employee,args.digest,args.computer,args.room,args.from_origin,args.to_origin)
        print('该版本的成员网页入口已登记：'+origin+'；未安装、未启用或重新配对。')
    elif args.cmd=='docker-host':
        from tenant_delivery import Delivery
        Delivery(store).register_docker_host(ACTOR,args.org,args.host,args.context,args.engine_id);print('已登记 Docker 主机；未创建容器。')
    elif args.cmd=='docker-seat-info':
        import json
        from tenant_delivery import Delivery
        print(json.dumps(Delivery(store).docker.seat_info(ACTOR,args.org,args.employee,args.digest)))
    elif args.cmd=='authorize-docker':
        from tenant_delivery import Delivery
        a=Delivery(store).authorize_docker(ACTOR,args.org,args.employee,args.digest,args.image_id,args.relay_id,args.boot_volume,pair_volume=args.pair_volume);print('Docker 席位已授权；尚未启用。修订',a['revision'])
    elif args.cmd=='seal-group-route':
        import json
        from group_routing import GroupRouting
        from route_release import RouteRelease
        from tenant_delivery import Delivery
        from store import canon,need
        raw=sys.stdin.buffer.read(4097);need(0<len(raw)<=4096,400,'INVALID_ROUTE_APPROVAL');request=json.loads(raw);need(type(request) is dict and set(request)=={'binding','approval'},400,'INVALID_ROUTE_APPROVAL');GroupRouting(store)
        signed=RouteRelease(Delivery(store)).seal(ACTOR,args.org,args.employee,request['binding'],request['approval'])
        with args.output.open('xb') as dest:dest.write(canon(signed).encode());dest.flush();os.fsync(dest.fileno())
        print('已签发单员工群路由附件，未安装、未启动。')
    elif args.cmd=='authorize-profile':
        from tenant_delivery import Delivery,WslTarget
        observed=Delivery(store,WslTarget(args.wsl_user)).authorize(ACTOR,args.org,args.employee,args.digest)
        print('WSL 已登记配置修订',observed['revision'],'；尚未安装。返回工作台刷新部署状态。')
    elif args.cmd=='sample':
        # Never seed an existing directory (could re-grant a suspended resource).
        with store.tx() as db:
            if db.execute('SELECT 1 FROM tenants LIMIT 1').fetchone():print('保留已有企业，不导入样例。');return
        for org,name in [('sample-a','青禾 · 示例企业'),('sample-b','云帆 · 示例企业')]:
            store.provision(org,name,'cumora-'+org,ACTOR)
            for kind,id,label in [('owner','contact','业务负责人'),('host','seat','示例席位（仅配置）'),('group','weekly','销售工作群'),('skill','summarize','周报整理'),('plugin','weekly-sales','只读周销售')]:store.resource(org,kind,id,label)
        print('已登记两家示例企业；未连接真实 IM 或主机。')
    else:
        if bool(args.open)==bool(args.session_pipe):ap.error('请选择一个管理入口交付方式')
        if args.session_pipe:
            import stat
            if not (sys.platform=='linux' and os.geteuid()!=0 and (args.membership_binding_stdin or args.handoff_fd is not None) and stat.S_ISFIFO(os.fstat(1).st_mode)):ap.error('需要非 root 受信宿主通道')
        channel=None
        if args.membership_fd is not None or args.membership_binding_stdin:
            import json,socket,stat
            from group_control import LocalChannel
            if not(sys.platform=='linux' and args.membership_binding_stdin and args.membership_fd is not None and args.membership_fd>=3 and stat.S_ISFIFO(os.fstat(0).st_mode)):ap.error('群核对只接受受信宿主的绑定管道和已连接 Unix 描述符')
            frame=sys.stdin.buffer.read(2049)
            if not 0<len(frame)<=2048:ap.error('群登记帧无效')
            channel=LocalChannel(socket.socket(fileno=args.membership_fd),json.loads(frame))
        if args.session_pipe and channel is not None:
            from group_control import GroupControl
            from tenant_delivery import Delivery
            enrolled=channel.binding;target=enrolled['target'];delivery=Delivery(store)
            if not GroupControl(delivery,channel).available(ACTOR,target['tenant'],target['employee'],enrolled['digest'],enrolled['revision']):raise SystemExit('GROUP_LAUNCH_NOT_READY')
        else:delivery=None
        handoff=None
        if args.handoff_fd is not None:
            if args.handoff_fd==args.membership_fd:ap.error('换机与群核对必须使用独立描述符')
            from handoff_console import from_pipe
            handoff=from_pipe(store,args.handoff_fd)
        srv,grant=make_server(store,ACTOR,args.port,delivery=delivery,group_channel=channel,handoff=handoff);url='http://127.0.0.1:'+str(srv.server_port)+'/'
        with srv:
            if args.session_pipe:
                import json
                print(json.dumps(dict(origin=url,grant=grant)),flush=True)
            elif not webbrowser.open(url+'#'+grant):raise SystemExit('无法自动打开浏览器；未启动服务。')
            if not args.session_pipe:print('企业工作台：'+url+'（仅本机；Ctrl+C 停止）',flush=True)
            srv.serve_forever()
if __name__=='__main__':
    try:main()
    except Problem as e:raise SystemExit(e.code)
    except KeyboardInterrupt:pass
