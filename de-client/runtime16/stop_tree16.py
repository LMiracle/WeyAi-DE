"""Stop one owned SDK tree, including children in independent process groups."""
import os,signal,time
from pathlib import Path


def stop_tree(proc):
    if proc is None or proc.poll() is not None:return
    held=[]
    deadline=time.monotonic()+4
    def freeze(pid,parent):
        try:
            fd=os.pidfd_open(pid)
            held.append(fd)
            stat=Path('/proc')/str(pid)/'stat'
            def fields():return stat.read_text().rsplit(')',1)[1].split()
            if int(fields()[1])!=parent:return
            signal.pidfd_send_signal(fd,signal.SIGSTOP)
            frozen.append(fd)
            while fields()[0] not in ('T','t','Z'):
                if time.monotonic()>deadline:raise TimeoutError('SDK_FREEZE')
                time.sleep(.01)
            for path in (stat.parent/'task').glob('*/children'):
                try:children=path.read_text().split()
                except FileNotFoundError:continue
                for child in children:freeze(int(child),pid)
        except (FileNotFoundError,ProcessLookupError):return
    frozen=[]
    try:freeze(proc.pid,os.getpid())
    finally:
        for fd in reversed(frozen):
            try:signal.pidfd_send_signal(fd,signal.SIGKILL)
            except ProcessLookupError:pass
        for fd in held:os.close(fd)
