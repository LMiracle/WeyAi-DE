from pathlib import Path
import importlib.util
HERE=Path(__file__).resolve().parent;QA=HERE.parent
if __name__=='__main__':
    spec=importlib.util.spec_from_file_location('scope_runner',QA/'tenant-runtime/run.py');host=importlib.util.module_from_spec(spec);spec.loader.exec_module(host);original=host.namespace_script
    def entry(source,nonce):
        old=b'qa/validation/tenant-runtime/scenario.py';data=original(source,nonce);assert data.count(old)==1;return data.replace(old,b'qa/validation/tenant-group-console/console_native.py')
    host.HERE=HERE;host.namespace_script=entry;host.SOURCES+=('de-server/tenant/docker_control.py', 'de-server/tenant/docker_target.py', 'de-server/tenant/docker_runtime_docker.py', 'qa/validation/tenant-runtime/run.py', 'qa/validation/tenant-runtime/scenario.py', 'qa/validation/tenant-group-membership/membership_case.py', 'de-client/group/tenant_membership.py', 'de-im/patches/employee-group-membership-read.patch', 'qa/validation/a02-web/namespace.sh', 'qa/validation/a02-web/worker.py', 'qa/validation/a02-web/im_start.sh', 'qa/validation/a02-web/scenario.py');host.SOURCES+=('de-server/tenant/group_control.py', 'de-client/group/membership_channel.py', 'de-server/tenant/web.py', 'de-server/tenant/runtime_gate.py', 'de-server/tenant/tenant_departure.py', 'qa/validation/tenant-group-console/console_native.py');raise SystemExit(host.main())