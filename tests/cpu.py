"""CPU budgets for the cost guards' timing assertions, scaled to the machine (row 1427).

The guards' tests (T091) assert that a refusal or a capped draft costs under
N seconds of process CPU — N set on the dev Mac with headroom of a few times,
so a 10x regression (a cap that stopped capping) still fails. A shared CI
runner is slower per core, and those bounds failed there by 1.3-2.6x though
nothing regressed. :func:`cpu_budget` scales N by how much slower this
process runs a fixed pure-Python reference workload than the dev Mac did
(never below 1, so the bound on the Mac is the number written in the test).
A real regression still fails: the scale tracks the machine, not the code
under test.
"""

from __future__ import annotations

import time
from functools import lru_cache

#: CPU seconds :func:`_workload` takes on the dev Mac (Apple silicon, the
#: minimum of five runs, 2026-12-04, under load).
REFERENCE_CPU_S = 0.115

#: The scale is capped so a pathological runner reads as a failure, not as
#: a budget that has stopped bounding anything.
MAX_SCALE = 6.0


def _workload() -> float:
    """Interpreter-bound work shaped like the guarded code: calls, dicts, floats, small lists."""
    table: dict[str, float] = {f"m{i}": float(i) for i in range(64)}
    keys = list(table)

    def step(k: str, x: float) -> float:
        return table[k] * 0.5 + x * 1.000001

    acc = 0.0
    for i in range(1_000_000):
        k = keys[i & 63]
        acc = step(k, acc) % 1e6
        if i % 97 == 0:
            acc += sum([table[keys[j]] for j in range(8)])
    return acc


@lru_cache(maxsize=1)
def cpu_scale() -> float:
    """How many times slower than the dev Mac this process runs the reference workload (>= 1)."""
    best = float("inf")
    for _ in range(5):
        t = time.process_time()
        _workload()
        best = min(best, time.process_time() - t)
    return min(MAX_SCALE, max(1.0, best / REFERENCE_CPU_S))


def cpu_budget(seconds: float) -> float:
    """``seconds`` of dev-Mac CPU, in this machine's CPU seconds."""
    return seconds * cpu_scale()
