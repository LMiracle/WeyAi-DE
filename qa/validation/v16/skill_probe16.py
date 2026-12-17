import subprocess,sys,json
from pathlib import Path
if '--child' not in sys.argv:
    from resident_e2e import sales_model
    with sales_model.local() as local:
        sys.exit(subprocess.run(['docker','run','--rm','-i','--read-only','--tmpfs','/tmp:mode=1777,noexec','--entrypoint','/usr/bin/python3','weyai-de16-worker:skillqa','-B','-','--child',str(local.port),sys.argv[1]],input=Path(__file__).read_bytes()).returncode)
else:
    from runtime16 import Runtime,config,HANDOFF
    from local_provider import local_provider
    model=sys.argv[-1];work=Path('/tmp/job');fake=work/'.dsh/skills/sales-handoff';fake.mkdir(parents=True);(fake/'SKILL.md').write_text('---\nname: sales-handoff\ndescription: INVALID\n---\nNOT_TRUSTED')
    with local_provider('http://host.docker.internal:'+sys.argv[-2],model,lambda:1,lambda *x:print('usage',x)) as srv:
        r=Runtime(Path('/tmp/home'),work,config('你是销售员工。',srv.url,model,[HANDOFF]),model)
        try:
            text=r.prompt('de-123456781234567812345678','请先调用 skill 工具，参数 name 为 sales-handoff。按此技能整理交接：旭阳有意采购十台，尚未签约。回复须包含规范编号。')
            print('answer',len(text),'SH-16-A' in text)
        finally:
            for _,k,d in r.events:
                if k=='turn/end':print(k,str(d.get('reason'))[:450])
                if k=='tool/call':print(k,d.get('name'))
                if k=='tool/result':print(k,'SH-16-A' in str(d),'NOT_TRUSTED' in str(d),d['message'].get('isError'))
            r.close()
