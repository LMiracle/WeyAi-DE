from pathlib import Path
import importlib.util
HERE=Path(__file__).resolve().parent;QA=HERE.parent
if __name__=='__main__':
    spec=importlib.util.spec_from_file_location('scope_runner',QA/'tenant-runtime/run.py');host=importlib.util.module_from_spec(spec);spec.loader.exec_module(host);original=host.namespace_script
    def entry(source,nonce):
        old=b'qa/validation/tenant-runtime/scenario.py';data=original(source,nonce);assert data.count(old)==1;return data.replace(old,b'qa/validation/tenant-prior-turn/case.py')
    host.HERE=HERE;host.namespace_script=entry;host.SOURCES+=('de-client/service/prior_turn.py', 'de-im/patches/member-retained-dm-read.patch', 'de-client/service/retained_turn.py', 'de-client/service/tenant_worker.py', 'de-client/distribution/tenant_profile_receiver.py', 'de-client/employee/employee.py', 'de-client/employee/engine.py', 'de-server/tenant/tenant_delivery.py', 'de-server/tenant/employees.py', 'de-server/tenant/store.py', 'de-server/release/tenant_signer.mjs', 'qa/validation/tenant-runtime/scenario.py', 'qa/validation/tenant-runtime/run.py', 'qa/validation/a02-web/worker.py', 'qa/validation/g01/g_im.py', 'qa/validation/g01/g_seats.py', 'qa/validation/a04-owner/people.py', 'qa/validation/a02-web/namespace.sh', 'qa/validation/release-web/seat_fixture.py');raise SystemExit(host.main())
