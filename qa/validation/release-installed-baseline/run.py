from pathlib import Path
import importlib.util
HERE=Path(__file__).resolve().parent;QA=HERE.parent
if __name__=='__main__':
    spec=importlib.util.spec_from_file_location('scope_runner',QA/'tenant-runtime/run.py');host=importlib.util.module_from_spec(spec);spec.loader.exec_module(host);original=host.namespace_script
    def entry(source,nonce):
        old=b'qa/validation/tenant-runtime/scenario.py';data=original(source,nonce);assert data.count(old)==1;return data.replace(old,b'qa/validation/release-installed-baseline/case.py')
    host.HERE=HERE;host.namespace_script=entry;host.SOURCES+=('de-server/release/installed_baseline.py', 'de-server/release/catalog.py', 'de-server/release/local_trial_host.py', 'de-server/release/control.py', 'de-server/release/offline_upgrade.py', 'de-server/release/ledger.py', 'de-server/release/receiver.py', 'de-client/distribution/install.py', 'de-client/distribution/employee_release.py', 'de-server/lifecycle/lifecycle.py', 'de-server/lifecycle/program_trial.py', 'de-server/lifecycle/rollback_acceptance.py', 'qa/validation/tenant-program-rollback/upstream.json', 'qa/validation/tenant-dsh-upgrade/candidate.json', 'qa/validation/tenant-runtime/scenario.py', 'qa/validation/tenant-runtime/run.py', 'qa/validation/a02-web/worker.py', 'qa/validation/g01/g_seats.py', 'qa/validation/a02-web/namespace.sh', 'qa/validation/release-web/seat_fixture.py');raise SystemExit(host.main())
