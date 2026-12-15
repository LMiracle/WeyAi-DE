from pathlib import Path
import importlib.util
HERE=Path(__file__).resolve().parent;QA=HERE.parent
if __name__=='__main__':
    spec=importlib.util.spec_from_file_location('scope_runner',QA/'tenant-runtime/run.py');host=importlib.util.module_from_spec(spec);spec.loader.exec_module(host);original=host.namespace_script
    def entry(source,nonce):
        old=b'qa/validation/tenant-runtime/scenario.py';data=original(source,nonce);assert data.count(old)==1;return data.replace(old,b'qa/validation/tenant-program-rollback/case.py')
    host.HERE=HERE;host.namespace_script=entry;host.SOURCES+=('de-server/lifecycle/program_trial.py', 'de-server/lifecycle/dsh_slot_probe.py', 'de-server/lifecycle/lifecycle.py', 'de-client/group/followup-work.mjs', 'de-client/employee/engine.py', 'qa/validation/tenant-followup-snapshot/writer.mjs', 'qa/validation/tenant-program-rollback/upstream.json', 'qa/validation/tenant-program-rollback/read-current.mjs');raise SystemExit(host.main())
