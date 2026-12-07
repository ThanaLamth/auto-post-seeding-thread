import os
import time
from contextlib import contextmanager

from kimq.config import ROOT

try:
    import msvcrt
except ImportError:
    msvcrt = None
    import fcntl

LOCK_DIR = ROOT / "data" / "locks"


class LockTimeout(RuntimeError):
    pass


def _try_lock(handle) -> None:
    if msvcrt:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


def _unlock(handle) -> None:
    if msvcrt:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


@contextmanager
def file_lock(name: str, wait_seconds: float = 900, poll: float = 5):
    LOCK_DIR.mkdir(parents=True, exist_ok=True)
    handle = open(LOCK_DIR / f"{name}.lock", "a+")
    deadline = time.monotonic() + wait_seconds
    while True:
        try:
            _try_lock(handle)
            break
        except OSError:
            if time.monotonic() >= deadline:
                handle.close()
                raise LockTimeout(name)
            time.sleep(poll)
    try:
        yield
    finally:
        _unlock(handle)
        handle.close()