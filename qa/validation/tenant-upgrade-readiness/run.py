from pathlib import Path
import importlib.util
HERE=Path(__file__).resolve().parent;QA=HERE.parent
if __name__=='__main__':
    spec=importlib.util.spec_from_file_location('scope_runner',QA/'tenant-runtime/run.py');host=importlib.util.module_from_spec(spec);spec.loader.exec_module(host);original=host.namespace_script
    def entry(source,nonce):
        old=b'qa/validation/tenant-runtime/scenario.py';data=original(source,nonce);assert data.count(old)==1;return data.replace(old,b'qa/validation/tenant-upgrade-readiness/case.py')
    host.HERE=HERE;host.namespace_script=entry;host.SOURCES+=('qa/validation/tenant-upgrade-readiness/live.py', 'de-server/lifecycle/upgrade_acceptance.py', 'qa/validation/tenant-dsh-upgrade/peer.py', 'de-client/service/retained_turn.py', 'qa/validation/tenant-dsh-upgrade/candidate.json', 'qa/validation/tenant-dsh-upgrade/runtime.py', 'qa/validation/tenant-upgrade-readiness/upgrade-probe.mjs', 'de-client/conversation/upgrade-turn-read.mjs', 'de-client/conversation/dsh-file-reader.mjs', 'de-client/conversation/dsh-file-cold.mjs', 'de-client/employee/engine.py', 'qa/validation/tenant-program-rollback/upstream.json', 'qa/validation/tenant-dsh-file-cold/case.py', 'qa/validation/tenant-runtime/scenario.py', 'qa/validation/tenant-runtime/run.py', 'qa/validation/a02-web/worker.py', 'qa/validation/g01/g_seats.py', 'qa/validation/a02-web/namespace.sh', 'qa/validation/release-web/seat_fixture.py');raise SystemExit(host.main())
