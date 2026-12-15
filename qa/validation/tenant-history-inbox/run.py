from pathlib import Path
import importlib.util
HERE=Path(__file__).resolve().parent;QA=HERE.parent
if __name__=='__main__':
    spec=importlib.util.spec_from_file_location('scope_runner',QA/'tenant-runtime/run.py');host=importlib.util.module_from_spec(spec);spec.loader.exec_module(host);original=host.namespace_script
    def entry(source,nonce):
        old=b'qa/validation/tenant-runtime/scenario.py';data=original(source,nonce);assert data.count(old)==1;return data.replace(old,b'qa/validation/tenant-history-inbox/case.py')
    host.HERE=HERE;host.namespace_script=entry;host.SOURCES+=('de-im/patches/employee-group-resume-read.patch', 'de-client/group/history-position.mjs', 'de-client/group/resume-installed-history.mjs', 'de-client/group/observe-installed-events.mjs', 'qa/validation/tenant-candidate-recheck/native_case.py', 'de-im/migrations/group-roster-clock.sql', 'de-im/patches/employee-group-candidate-basis.patch');host.SOURCES+=('de-client/group/history-inbox.mjs','de-client/group/receive-installed-history.mjs', 'qa/validation/tenant-history-inbox/crash-before-output.mjs', 'qa/validation/tenant-group-resume/case.py');raise SystemExit(host.main())