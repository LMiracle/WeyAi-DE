"""Windows host: reuse the private WSL supervisor and its cleanup/readback receipt."""
import importlib.util
from pathlib import Path

HERE=Path(__file__).resolve().parent

def main():
    spec=importlib.util.spec_from_file_location('ui_supervisor',HERE.parent/'tenant-runtime/run.py')
    h=importlib.util.module_from_spec(spec);spec.loader.exec_module(h)
    make=h.namespace_script
    def entry(template,nonce):
        s=make(template,nonce);old=b'qa/validation/tenant-runtime/scenario.py'
        if s.count(old)!=1:raise ValueError('NAMESPACE_TEMPLATE')
        return s.replace(old,b'qa/validation/tenant-departure-ui/scenario.py')
    h.HERE=HERE;h.namespace_script=entry
    h.SOURCES=('de-server/tenant/web.py','de-server/tenant/store.py','de-server/tenant/app.js','de-server/tenant/app.css','de-server/tenant/index.html','de-server/tenant/employees.py','de-server/tenant/runtime_gate.py','de-server/tenant/tenant_departure.py','de-server/tenant/tenant_delivery.py','de-server/release/tenant_signer.mjs','qa/validation/tenant-profile/test_activation.py','qa/validation/tenant-runtime/run.py','qa/validation/release-web/seat_fixture.py')
    return h.main()
if __name__=='__main__':raise SystemExit(main())
