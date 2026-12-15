"""Run one offline tenant-console activation acceptance in the existing WSL scope."""
import importlib.util
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
RUNTIME = HERE.parent / 'tenant-runtime'
EXTRA_SOURCES = (
    'de-client/service/tenant_activation.py',
    'de-server/tenant/runtime_gate.py',
    'de-server/tenant/web.py',
    'de-server/tenant/index.html',
    'de-server/tenant/app.js',
    'de-server/tenant/app.css',
    'qa/validation/tenant-runtime/run.py',
    'qa/validation/tenant-runtime/scenario.py',
)


def main():
    # Isolated module instance: keep the existing host supervisor, cleanup,
    # 360s scope and sanitized receipt parser; replace only its guest and output.
    spec = importlib.util.spec_from_file_location('_activation_runtime_run', RUNTIME / 'run.py')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    namespace_script = host.namespace_script
    previous = b'qa/validation/tenant-runtime/scenario.py'
    guest = b'qa/validation/tenant-activation/scenario.py'

    def retarget(template, nonce):
        script = namespace_script(template, nonce)
        if script.count(previous) != 1 or not re.fullmatch('[a-f0-9]{16}', nonce):
            raise ValueError('ACTIVATION_GUEST_TEMPLATE')
        return script.replace(previous, guest)

    host.HERE = HERE
    host.SOURCES += EXTRA_SOURCES
    host.namespace_script = retarget
    return host.main()


if __name__ == '__main__':
    raise SystemExit(main())
