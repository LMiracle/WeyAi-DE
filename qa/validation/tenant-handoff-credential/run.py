from pathlib import Path
import importlib.util
HERE=Path(__file__).resolve().parent;QA=HERE.parent
if __name__=='__main__':
    spec=importlib.util.spec_from_file_location('scope_runner',QA/'tenant-runtime/run.py');host=importlib.util.module_from_spec(spec);spec.loader.exec_module(host);original=host.namespace_script
    def entry(source,nonce):
        old=b'qa/validation/tenant-runtime/scenario.py';data=original(source,nonce);assert data.count(old)==1;return data.replace(old,b'qa/validation/tenant-handoff-credential/case.py')
    host.HERE=HERE;host.namespace_script=entry;host.SOURCES+=('de-server/lifecycle/lifecycle.py', 'de-im/patches/employee-group-membership-read.patch', 'de-im/.t02-cache/runtime/server/src/agents/runtime/server.ts', 'de-im/.t02-cache/runtime/server/src/agents/runtime/wake-bus.ts', 'de-im/.t02-cache/runtime/server/src/agents/computer/registry.ts', 'de-im/.t02-cache/runtime/server/src/api/router.ts', 'de-im/.t02-cache/runtime/server/src/agents/runtime/authorization.ts', 'de-im/.t02-cache/runtime/server/src/db/migrations/0008-agent-provider-profile.ts', 'de-im/.t02-cache/runtime/server/src/agents/runtime/jwt.ts');raise SystemExit(host.main())
