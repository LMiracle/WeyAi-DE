from pathlib import Path
import importlib.util
HERE=Path(__file__).resolve().parent;QA=HERE.parent
if __name__=='__main__':
    spec=importlib.util.spec_from_file_location('scope_runner',QA/'tenant-runtime/run.py');host=importlib.util.module_from_spec(spec);spec.loader.exec_module(host);original=host.namespace_script
    def entry(source,nonce):
        old=b'qa/validation/tenant-runtime/scenario.py';data=original(source,nonce);assert data.count(old)==1;return data.replace(old,b'qa/validation/tenant-delivery-unknown/case.py')
    host.HERE=HERE;host.namespace_script=entry;host.SOURCES+=('de-client/group/history-effect.mjs', 'de-client/group/execute-history-followup.mjs', 'de-client/group/followup-work.mjs', 'qa/validation/tenant-effect-reconcile/fault.mjs', 'de-client/group/receive-installed-history.mjs', 'de-client/group/history-position.mjs', 'de-client/group/history-inbox.mjs', 'qa/validation/tenant-group-resume/case.py');host.SOURCES+=('de-client/group/deliver-followup-result.mjs', 'de-client/group/result-reply.mjs', 'de-im/patches/employee-result-delivery-receipt.patch', 'de-im/migrations/group-delivery-receipt.sql', 'qa/validation/tenant-delivery-unknown/cut.mjs');host.SOURCES+=('qa/validation/tenant-result-reply/case.py',);raise SystemExit(host.main())