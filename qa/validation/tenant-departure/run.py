"""Run a fresh private WSL validation. No UI is required in API mode."""
import importlib.util
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
QA = HERE.parent
EXTRA = (
    'de-client/service/tenant_activation.py', 'de-client/service/tenant_launch.py',
    'de-client/service/tenant_retire.py', 'de-client/service/tenant_im_departure.py',
    'de-server/tenant/runtime_gate.py', 'de-server/tenant/tenant_departure.py',
    'de-server/tenant/web.py', 'qa/validation/tenant-runtime/run.py',
    'qa/validation/tenant-runtime/scenario.py', 'qa/validation/tenant-activation/scenario.py',
    'qa/spikes/weekly-dm/im/human.mjs', 'qa/validation/tenant-departure/broker-root.sh',
)


def main():
    args = sys.argv[1:]
    if not args or args[0] != 'accept' or len(args[1:]) != len(set(args[1:])) or set(args[1:]) - {'--ui','--strict-launch'}:
        raise SystemExit('usage: python -B qa/validation/tenant-departure/run.py accept [--ui] [--strict-launch]')
    if not sys.dont_write_bytecode:
        raise SystemExit('use python -B to keep sibling test directories read-only')
    ui, strict = '--ui' in args, '--strict-launch' in args
    sys.argv[1:] = ['accept']
    spec = importlib.util.spec_from_file_location('_departure_runtime_run', QA/'tenant-runtime/run.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    namespace = host.namespace_script

    def retarget(template, nonce):
        script = namespace(template, nonce)
        # Replace only PID 1's entry; keep the A02 mount/network admission unchanged.
        old = b'qa/validation/tenant-runtime/scenario.py'
        if script.count(old) != 1:
            raise ValueError('DEPARTURE_NAMESPACE_TEMPLATE')
        guest = b'qa/validation/tenant-departure/scenario.py'
        text = script.replace(old, guest)
        return text.rstrip() + (b' ui' if ui else b' api') + (b' strict\n' if strict else b' qa\n')

    host.HERE = HERE
    host.SOURCES += EXTRA
    if ui:
        host.SOURCES += ('qa/validation/tenant-departure-ui/driver.py',
                         'qa/validation/tenant-departure-ui/browser.py',
                         'de-server/tenant/index.html', 'de-server/tenant/app.js', 'de-server/tenant/app.css')
    host.namespace_script = retarget
    return host.main()


if __name__ == '__main__':
    raise SystemExit(main())
