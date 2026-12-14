import threading
import time
from collections import Counter
from contextlib import contextmanager


STATS = Counter()
_lock = threading.Lock()


def bump(key: str, n: float = 1) -> None:
    with _lock:
        STATS[key] += n


@contextmanager
def stage(name: str):
    started = time.perf_counter()
    with _lock:
        calls = STATS["calls"]
        backoff = STATS["backoff_s"]
    try:
        yield
    finally:
        elapsed = time.perf_counter() - started
        with _lock:
            calls_made = STATS["calls"] - calls
            backoff_s = STATS["backoff_s"] - backoff
        print(
            f"[{name}] {elapsed:.1f}s wall, {calls_made} calls, "
            f"{backoff_s:.0f}s backoff (summed across threads)"
        )
