"""Windows entry point: one loopback-only A02 scope, no customer accounts or host changes."""
from pathlib import Path
import importlib.util

HERE=Path(__file__).resolve().parent
QA=HERE.parent

def main():
    spec=importlib.util.spec_from_file_location('targeted_supervisor',QA/'tenant-runtime/run.py');host=importlib.util.module_from_spec(spec);spec.loader.exec_module(host)
    original=host.namespace_script
    def entry(s,n):
        raw=original(s,n);old=b'qa/validation/tenant-runtime/scenario.py'
        if raw.count(old)!=1:raise ValueError('NAMESPACE_TEMPLATE')
        return raw.replace(old,b'qa/validation/targeted-pair-flow/scenario.py')
    host.HERE=HERE;host.namespace_script=entry
    host.SOURCES+=('de-im/patches/employee-targeted-pair.patch','de-im/migrations/employee-targeted-pair.sql',
        'de-client/service/tenant_pairing.py','de-client/service/tenant_pairing_im.py','de-client/service/tenant_activation.py','de-client/service/tenant_launch.py','de-client/service/tenant_retire.py','de-client/service/tenant_im_departure.py',
        'de-server/tenant/pairing_control.py','de-server/tenant/runtime_gate.py','de-server/tenant/tenant_departure.py','de-server/tenant/web.py',
        'qa/validation/tenant-windows-chat/guest.py','qa/validation/tenant-windows-chat/cumora_ui.py','de-server/tenant/index.html','de-server/tenant/app.js','qa/validation/tenant-runtime/run.py','qa/validation/tenant-runtime/scenario.py','qa/validation/tenant-departure/scenario.py','qa/validation/tenant-departure/fixture.py','qa/validation/tenant-departure/broker-root.sh','qa/validation/tenant-activation/scenario.py')
    return host.main()
if __name__=='__main__':raise SystemExit(main())
