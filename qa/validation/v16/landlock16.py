from pathlib import Path
from sandbox16 import enter
import os
root=Path('/tmp/unit');root.mkdir();home=root/'home';work=root/'work'
for p in home,work:p.mkdir()
private=root/'control';private.write_text('synthetic');(work/'alias').symlink_to(private)
enter(home,work)
for p in private,work/'alias',Path('/app/runtime16/runtime.lock.json'):
    try:p.read_bytes()
    except PermissionError:continue
    raise AssertionError(p)
for p in home,work:
    (p/'test').write_bytes(b'OK');assert (p/'test').read_bytes()==b'OK'
print('PASS Landlock: home/work allowed; sibling, symlink, app denied')
