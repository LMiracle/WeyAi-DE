"""Per-employee owner DM integration. No external endpoint or key in DSH."""
import hashlib,tempfile
from pathlib import Path
from employee_identity import system
from chat_voice import VOICE,deliverable
from model_bridge import require
from runtime16 import Runtime,config,preset,SKILLS,verify_skill
from local_provider import local_provider

def attach(host,model,boot):
    plugins=boot['plugins'];signed=None
    if 'signedSkill' in boot:
        from signed_skill16 import verified
        require(not model.external,'LOCAL_PLUGINS_ONLY')
        name,signed,digest=verified(boot['signedSkill'],boot['tenant'],boot['employee'],boot['skillRevision'])
        require(name in plugins and digest==boot.get('skillDigest'),'SKILL_SCOPE')
        # Reuse the native filesystem+skill plugin pair, not the embedded text.
        plugins=[next(iter(SKILLS)) if p==name else p for p in plugins]
    import re,json
    from contextlib import ExitStack
    capabilities=boot.get('repository',[])
    repo_skills={};repo_tools=[]
    if capabilities:
        require(type(capabilities) is list and len(capabilities)<=10 and signed is None,'REPO_INVALID')
        for item in capabilities:
            if item['kind']=='skill':
                require(len(repo_skills)<8 and item['name'] not in repo_skills and not set(SKILLS).intersection(plugins),'REPO_CONFLICT')
                require(re.fullmatch('[a-z0-9]+(?:-[a-z0-9]+)*',item['name']) and len(item['name'])<=64,'REPO_INVALID')
                require(hashlib.sha256(item['document'].encode()).hexdigest()==item['digest'],'REPO_DIGEST')
                repo_skills[item['name']]=item['document']
            else:
                tools=item.get('tools') if 'tools' in item else [item.get('tool')]
                require(item['kind']=='plugin' and type(tools) is list and 1<=len(tools)<=2 and
                        ('tools' not in item or 'tool' not in item) and 'tool-fs' in plugins,'REPO_INVALID')
                for tool in tools:
                    require(tool not in repo_tools and tool in ('tool-str-replace-editor','tool-present'),'REPO_INVALID')
                    require(Path('/opt/dsh/apps/cli/node_modules/@deepseek-ai/dsh-'+tool+'/lib/index.js').is_file(),'REPO_ENGINE')
                    repo_tools.append(tool)
    def configure_repository(patch,resources):
        entries=next(p['config']['plugins'] for p in patch if p['id']=='preset-standard')
        for tool in repo_tools:entries.append(dict(id=tool,name='@deepseek-ai/dsh-'+tool))
        if repo_skills:
            folder=Path(resources.enter_context(tempfile.TemporaryDirectory(prefix='skill16-',dir='/tmp')))
            for name,document in repo_skills.items():
                target=folder/name;target.mkdir(mode=0o700)
                (target/'SKILL.md').write_bytes(document.encode())
            entries.extend([dict(id='skill-filesystem',name='@deepseek-ai/dsh-skill-filesystem',config=dict(includeDefaultRoots=False,watch=False,customSkillDirs=[str(folder)])),dict(id='tool-skill',name='@deepseek-ai/dsh-tool-skill')])
    require(not model.external or (host.dsh_workspace and boot.get('sealedGrant')),'WORKSPACE_GRANT')
    require(type(plugins) is list and all(k in (*SKILLS,'tool-fs','tool-fs-search','tool-todo','tool-bash') for k in plugins),'PLUGIN_DENIED')
    if 'tool-bash' in plugins:
        require(not model.external and model.name=='qwen3:4b' and plugins in (
            ['tool-bash'],['tool-bash','tool-fs','tool-fs-search','tool-todo']),'BASH_SCOPE')
        require(Path('/bin/bash').resolve(strict=True)==Path('/opt/de-shell/bash'),'BASH_BOUNDARY')
    policy='先判断用户要求的关键信息是否齐全。若缺少必须由用户确认的信息，直接用一句话询问缺失项，立即结束本轮，不调用工具、不编造、不生成草稿。收到补充后结合原要求继续完成。'
    if set(plugins)&SKILLS.keys():
        policy+='按要求调用一次技能，读完立即输出简短交接单。仅用原始事实，不增加任何期限或承诺。'
    if 'tool-bash' in plugins:
        policy+='附件位于工作区，使用 bash 处理文件。必须通过工具接口调用，不在回复里展示工具调用 JSON。仅在当前目录工作，不能联网。工具 stderr 中的 landlock-run 和 DE shell 是隔离提示，不代表命令失败；以退出码和实际文件为准，写入后检查结果。仅在对方明确要求文件时才交付新的 txt 或 md 文件。'
    if 'tool-fs' in plugins:
        policy+='信息齐全时按需使用工具，仅在用户明确要求交付文件时才用 write 写入工作区根目录的新文件，成功后回复文件名。'
    if model.name=='qwen2.5:1.5b' and not model.external:
        policy='普通对话直接用 final 回复，不要输出工具调用 JSON。仅文件任务按需使用工具，缺必要信息先询问。'
    persona=system(host.profile,policy+VOICE,literal_intro=model.external or model.name!='qwen2.5:1.5b')
    preset(persona,plugins)
    for selected in set(plugins)&SKILLS.keys():
        require(not model.external,'LOCAL_PLUGINS_ONLY')
        if signed is None:verify_skill(selected)
    stack=ExitStack();runtime=origin=sid=None;resumed=False
    if capabilities:
        # Run SDK initialization before accepting the employee; do not send a model prompt.
        with ExitStack() as scratch:
            folder=Path(scratch.enter_context(tempfile.TemporaryDirectory(prefix='repo21-',dir='/tmp')))
            trial=config(persona,'http://127.0.0.1:1/v1',model.name,plugins)
            configure_repository(trial,scratch)
            probe=Runtime(folder/'home',host.workspace.root,trial,model.name)
            try:probe.rpc('shutdown',{})
            finally:probe.close()
        host.repository_hashes=[item['sha256'] for item in capabilities]
    bridge=host.bridge;step=generation=0
    def close():
        nonlocal runtime,origin,sid
        origin=None
        if runtime is not None and runtime.p.poll() is None:
            try:
                runtime.rpc('shutdown',{})
                runtime.p.wait(8)
            except Exception:pass
        runtime=sid=None;stack.close()
    def reserve():
        nonlocal step
        require(origin is not None,'NO_ACTIVE_TURN')
        claim=bridge.reserve_dsh(origin,step,generation);step+=1;return claim
    server=None
    from memory16 import OwnerMemory
    enabled=not model.external or (getattr(model,'wey_token',False) and host.dsh_workspace)
    memory=OwnerMemory(host,boot,model,reserve) if enabled else None
    host.memory_status='ready' if enabled else 'external_off'
    def turn(mid,room,text,identity,group=True):
        nonlocal runtime,origin,step,generation,server,sid,resumed
        key='de-'+hashlib.sha256(json.dumps([boot['tenant'],boot['employee'],group,room]+([boot['skillRevision']] if not group and boot.get('skillRevision') else [])).encode()).hexdigest()[:24]
        # Interrupted tool conversations may contain an unmatched call. Keep
        # the old SDK store for audit, but never resume/replay that command.
        if not group and 'tool-bash' in plugins:
            epoch=host.folder/'dsh-state'/'bash-epoch'
            if epoch.exists():
                token=epoch.read_text(encoding='ascii')
                require(re.fullmatch('[0-9a-f]{24}',token),'DSH_STATE')
                key='de-'+hashlib.sha256((key+token).encode()).hexdigest()[:24]
        try:
            if sid!=key or runtime is None or runtime.p.poll() is not None:
                close();home=host.folder/'dsh-state'/key
                work=home/'room' if group else host.workspace.root
                require(home.resolve()==home and work.resolve()==work,'DSH_STATE')
                server=stack.enter_context(local_provider(model.target[1],model.name,reserve,bridge.receipt,remote=model.headers if model.external else None))
                patch=config(identity,server.url,model.name,[] if group else plugins)
                if capabilities and not group:configure_repository(patch,stack)
                if signed is not None and not group:
                    folder=Path(stack.enter_context(tempfile.TemporaryDirectory(prefix='skill16-',dir='/tmp')))
                    target=folder/'sales-handoff';target.mkdir(mode=0o700)
                    (target/'SKILL.md').write_bytes(signed)
                    items=next(p['config']['plugins'] for p in patch if p['id']=='preset-standard')
                    provider=next(p for p in items if p['id']=='skill-filesystem')
                    provider['config']['customSkillDirs']=[str(folder)]
                runtime=Runtime(home,work,patch,model.name)
                stack.callback(runtime.close);sid=key
                resumed=runtime.resume_existing(home,sid)
            origin=mid;step=0;generation=bridge.generation
            assert server is not None
            original=text
            if not group and memory:
                server.memory_notice=memory.invoke(sid,mid,original)
                bridge._active(generation)
            # Distinguish the new human turn from SDK reminders in resumed rooms.
            if group and resumed and model.name=='qwen2.5:1.5b' and not model.external:
                text='群成员当前消息：'+text
            # Separate the DM from profile and SDK context starting with turn one.
            if not group and model.name=='qwen2.5:1.5b' and not model.external:
                text='私聊消息：'+text
            try:answer=runtime.prompt(sid,text)
            except Exception:
                if server.fault:raise ValueError(server.fault) from None
                raise
            if not group and 'tool-bash' in plugins and not any(k=='tool/call' for _,k,_ in runtime.events):
                # Never dispatch model text. Ask the SDK for one proper tool turn.
                try:proposal=json.loads(answer)
                except ValueError:proposal=None
                if isinstance(proposal,dict) and proposal.get('name')=='bash' and 'arguments' in proposal:
                    answer=runtime.prompt(sid,'刚才只显示了工具描述，尚未执行。请通过原生工具完成用户原要求，核实结果并回复，不要输出 JSON。')
                    require(any(k=='tool/call' for _,k,_ in runtime.events),'TOOL_NOT_CALLED')
            if server.fault:raise ValueError(server.fault)
            require(step,'MODEL_NO_REQUEST')
            bridge._active(generation);model.last=model.name;host.plugin_status='active'
            (host.folder/'dsh-state'/key/'initialized').touch()
            for i,(_,kind,d) in enumerate(runtime.events):
                if kind=='tool/call':bridge.audit(mid,i,d['name'],'called')
            if not group and memory:
                server.memory_notice=''
                memory.defer(sid,mid,original,answer)
                bridge._active(generation)
            return answer
        except Exception:
            close();raise
        finally:origin=None
    def reply(job):
        ws=host.workspace;before=set(ws.names())
        prompt=job['messages'][-1]['content']
        if job.get('files'):
            require('tool-fs' in plugins or 'tool-bash' in plugins,'PLUGIN_REQUIRED')
            # Keep the user's response constraints last, not the storage metadata.
            prompt='本条附件在工作区：'+job['files']+'\n用户要求：'+prompt
        answer=turn(job['origin'],boot['direct'],prompt,persona,False)
        if not deliverable(job['messages'][-1]['content']):return answer
        for name in sorted(set(ws.names())-before):
            if name not in answer or not re.fullmatch(r'[\w][\w .-]{0,62}\.(md|txt)',name,re.I):continue
            path=ws.check(ws.path(name))
            require(path.stat().st_nlink==1 and 0<path.stat().st_size<=65536,'DOCUMENT_SIZE')
            data=ws.read(name);data.decode('utf8');bridge._active(generation)
            host.peer._deliver(job['origin'],name,'text/markdown' if name.lower().endswith('.md') else 'text/plain',data)
        return answer
    def group_reply(mid,room,text,identity):
        # Keep the owner's process resident; group tools and private context never coexist.
        nonlocal stack,runtime,origin,sid,resumed,server
        saved=stack,runtime,origin,sid,resumed,server
        stack=ExitStack();runtime=origin=sid=server=None;resumed=False
        try:return turn(mid,room,text,identity,True)
        finally:
            try:close()
            finally:stack,runtime,origin,sid,resumed,server=saved
    # SDK switches (including group turns) are not employee shutdowns.
    def shutdown():
        try:
            if memory:memory.close()
        finally:close()
    host.dsh_reply=reply;host.dsh_group=group_reply;host.dsh_close=shutdown
    # Re-attachment after a skill switch must replace, not stack, resume hooks.
    if not hasattr(host,'_resume_without_memory'):host._resume_without_memory=host.resume
    def resume(until):
        host._resume_without_memory(until)
        if memory:memory.start()
    host.resume=resume
    def interrupt():
        if memory:memory.cancel()
        from stop_tree16 import stop_tree
        active=runtime
        if active is not None and active.p.poll() is None:
            import os,secrets
            folder=host.folder/'dsh-state'
            pending=folder/'bash-epoch.tmp'
            with pending.open('w',encoding='ascii') as f:
                f.write(secrets.token_hex(12));f.flush();os.fsync(f.fileno())
            pending.replace(folder/'bash-epoch')
            stop_tree(active.p)
    host.dsh_interrupt=interrupt
    host.dsh_pid=lambda:runtime.p.pid if runtime else None
    host.dsh_resumed=lambda:resumed
