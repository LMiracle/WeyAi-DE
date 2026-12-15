from pathlib import Path
import importlib.util
HERE=Path(__file__).resolve().parent;QA=HERE.parent
if __name__=='__main__':
    spec=importlib.util.spec_from_file_location('scope_runner',QA/'tenant-runtime/run.py');host=importlib.util.module_from_spec(spec);spec.loader.exec_module(host);original=host.namespace_script
    def entry(source,nonce):
        old=b'qa/validation/tenant-runtime/scenario.py';data=original(source,nonce);assert data.count(old)==1;return data.replace(old,b'qa/validation/tenant-migration-reader/case.py')
    host.HERE=HERE;host.namespace_script=entry;host.SOURCES+=('de-server/lifecycle/migration_readback.py', 'de-server/lifecycle/legacy_lookup_probe.mjs', 'de-server/lifecycle/rollback_preflight.py', 'de-client/group/followup-work.mjs', 'de-server/lifecycle/lifecycle.py', 'qa/validation/tenant-followup-snapshot/writer.mjs', 'qa/validation/tenant-migration-reader/raw-reader.mjs');raise SystemExit(host.main())
