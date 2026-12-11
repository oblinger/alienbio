"""numpy's lognormal / poisson / exponential samplers, pinned across platforms (row 1429).

Row 1427 made the uniform and normal draws platform-exact; these three go
through libm ``exp``/``log`` inside numpy and are pinned here at every call
site in ``src/``, with the values recorded on the dev Mac, so the Linux CI
runner says whether they agree bit for bit.

Regenerate the pin (only with a recorded reason):
``.venv/bin/python tests/unit/test_draw_samplers.py``.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from alienbio.spec_lang import builtins
from alienbio.suite.blocks import PoissonSchedule, _draw_poisson_times
from alienbio.suite.dist import LogNormal, Seed

PIN = Path(__file__).with_name("draw_samplers_pinned.json")
N = 400


def _ctx(seed: int) -> SimpleNamespace:
    return SimpleNamespace(rng=np.random.default_rng(seed))


def dist_lognormal() -> list[str]:
    out = []
    for mean, sigma in [(0.0, 1.0), (1.0, 0.3), (-2.0, 0.5), (0.7, 2.0)]:
        d = LogNormal(mean, sigma)
        out += [d.sample(Seed(1429 * 1000 + i)).hex() for i in range(N)]
    return out


def builtins_lognormal() -> list[str]:
    out = []
    for mean, sigma in [(0.0, 1.0), (1.0, 0.3), (-2.0, 0.5), (0.7, 2.0)]:
        ctx = _ctx(14291)
        out += [builtins.lognormal(mean, sigma, ctx=ctx).hex() for _ in range(N)]
    return out


def builtins_poisson() -> list[str]:
    out = []
    for lam in [0.5, 3.0, 9.5, 10.0, 25.0, 300.0, 1e5]:
        ctx = _ctx(14292)
        out += [str(builtins.poisson(lam, ctx=ctx)) for _ in range(N)]
    return out


def builtins_exponential() -> list[str]:
    out = []
    for scale in [1.0, 0.1, 3.7, 1e3]:
        ctx = _ctx(14293)
        out += [builtins.exponential(scale, ctx=ctx).hex() for _ in range(N)]
    return out


def poisson_times() -> list[str]:
    out = []
    for lam, horizon in [(2.0, 50.0), (0.3, 300.0), (17.0, 20.0)]:
        for i in range(8):
            out += [t.hex() for t in _draw_poisson_times(Seed(14294 * 100 + i), PoissonSchedule(lam, horizon))]
            out.append("|")
    return out


CASES = {
    "dist_lognormal": dist_lognormal,
    "builtins_lognormal": builtins_lognormal,
    "builtins_poisson": builtins_poisson,
    "builtins_exponential": builtins_exponential,
    "poisson_times": poisson_times,
}


def _ulps(a: str, b: str) -> str:
    try:
        x, y = float.fromhex(a), float.fromhex(b)
    except ValueError:
        return f"{a} vs {b}"
    return f"{abs(x - y) / math.ulp(max(abs(x), abs(y))):.0f} ulp"


@pytest.mark.parametrize("name", list(CASES))
def test_draw_samplers_pinned(name):
    want = json.loads(PIN.read_text())[name]
    got = CASES[name]()
    assert len(got) == len(want), f"{name}: {len(got)} values, pinned {len(want)}"
    diffs = [(i, w, g) for i, (w, g) in enumerate(zip(want, got)) if w != g]
    assert not diffs, f"{name}: {len(diffs)}/{len(want)} differ; first: " + "; ".join(
        f"[{i}] {w} -> {g} ({_ulps(w, g)})" for i, w, g in diffs[:12]
    )


if __name__ == "__main__":
    PIN.write_text(json.dumps({k: f() for k, f in CASES.items()}, indent=0) + "\n")
