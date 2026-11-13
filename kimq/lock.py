import msvcrt
import os
import time
from contextlib import contextmanager

from kimq.config import ROOT

LOCK_DIR = ROOT / "data" / "locks"


class LockTimeout(RuntimeError):
    pass


@contextmanager
def file_lock(name: str, wait_seconds: float = 900, poll: float = 5):
    LOCK_DIR.mkdir(parents=True, exist_ok=True)
    handle = open(LOCK_DIR / f"{name}.lock", "a+")
    deadline = time.monotonic() + wait_seconds
    while True:
        try:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            break
        except OSError:
            if time.monotonic() >= deadline:
                handle.close()
                raise LockTimeout(name)
            time.sleep(poll)
    try:
        yield
    finally:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        handle.close()