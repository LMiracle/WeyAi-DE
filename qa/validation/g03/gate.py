"""One approved local provider result is held; a release is never inferred from elapsed time."""
from contextlib import contextmanager
from threading import Event,Lock
from time import monotonic_ns
class Gate:
    def __init__(self):self.lock=Lock();self.slot=None
    @contextmanager
    def armed(self):
        slot={'arrived':Event(),'release':Event(),'trace':{}}
        with self.lock:assert self.slot is None;self.slot=slot
        try:yield slot
        finally:
            slot['release'].set()
            with self.lock:self.slot=None
    def on_result(self,record):
        with self.lock:
            slot=self.slot
            if slot is None:return
            assert not slot['arrived'].is_set() and record['kind']=='answer'
            slot['trace'].update(call=record['id'],result_sha256=record['result_sha256'],draft=record['answer'],tool_result_ns=monotonic_ns());slot['arrived'].set()
        assert slot['release'].wait(10) and 'release_ns' in slot['trace'],'GATE_TIMEOUT'
        slot['trace']['responding_ns']=monotonic_ns()
