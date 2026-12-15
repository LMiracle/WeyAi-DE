from pathlib import Path
import importlib.util
HERE=Path(__file__).resolve().parent;QA=HERE.parent
if __name__=='__main__':
    spec=importlib.util.spec_from_file_location('scope_runner',QA/'tenant-runtime/run.py');host=importlib.util.module_from_spec(spec);spec.loader.exec_module(host);original=host.namespace_script
    def entry(source,nonce):
        old=b'qa/validation/tenant-runtime/scenario.py';data=original(source,nonce);assert data.count(old)==1;return data.replace(old,b'qa/validation/tenant-route-release/native_case.py')
    host.HERE=HERE;host.namespace_script=entry;host.SOURCES+=('de-server/tenant/route_release.py', 'de-client/distribution/tenant_route_receiver.py', 'de-client/group/frozen-routing.mjs', 'de-client/group/installed-routing.mjs', 'de-server/tenant/group_routing.py', 'de-server/tenant/group_control.py', 'de-server/tenant/manage.py', 'de-client/group/addressing.mjs', 'qa/validation/tenant-route-release/native_case.py', 'qa/validation/tenant-route-release/decide.mjs', 'qa/validation/tenant-runtime/scenario.py', 'qa/validation/tenant-runtime/run.py', 'qa/validation/a02-web/namespace.sh', 'qa/validation/a02-web/worker.py', 'de-server/tenant/runtime_gate.py', 'de-server/tenant/docker_control.py');raise SystemExit(host.main())
