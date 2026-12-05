"""Platform-independent uniform and normal draws (row 1427).

numpy's ``uniform``/``normal`` fuse their multiply-add on arm64 macOS and not
on x86-64 Linux, so a quarter of the draws differed by an ulp across the two
and no golden pinned on a Mac held in CI. ``alienbio.infra.draws`` defines the
draw once — numpy's stream, an exactly rounded fused multiply-add.
"""

from __future__ import annotations

import hashlib
import re
from fractions import Fraction
from pathlib import Path

import numpy as np
import pytest

from alienbio.infra.draws import fused_multiply_add, normal_draw, uniform_draw

REPO = Path(__file__).resolve().parents[2]


def _exact(a: float, b: float, c: float) -> float:
    return float(Fraction(a) * Fraction(b) + Fraction(c))


def test_fused_multiply_add_rounds_once():
    # 0.1 + 0.9 * u: the unfused form rounds the product first and lands an ulp off
    u = 0.6369616873214543
    assert 0.1 + 0.9 * u == 0.6732655185893088
    assert fused_multiply_add(0.9, u, 0.1) == 0.6732655185893089 == _exact(0.9, u, 0.1)


@pytest.mark.parametrize("low,high", [(0.1, 1.0), (-1.0, 1.0), (0.8, 1.2)])
def test_uniform_draw_reads_numpys_stream(low, high):
    a, b = np.random.default_rng(7), np.random.default_rng(7)
    got = uniform_draw(a, low, high, size=500)
    u = b.random(500)
    assert got.shape == (500,)
    assert all(g == _exact(high - low, float(x), low) for g, x in zip(got, u))
    assert isinstance(uniform_draw(np.random.default_rng(3), low, high), float)
    # the stream advances exactly as numpy's would
    assert a.random() == b.random()


def test_normal_draw_reads_numpys_stream():
    a, b = np.random.default_rng(11), np.random.default_rng(11)
    got = normal_draw(a, 2.5, 1.7, size=(20, 25))
    z = b.standard_normal((20, 25))
    assert got.shape == (20, 25)
    assert all(g == _exact(1.7, float(x), 2.5) for g, x in zip(got.ravel(), z.ravel()))
    assert a.random() == b.random()


def test_draws_are_pinned_across_platforms():
    """One hash, the same on the dev Mac and the Linux CI runner."""
    rng = np.random.default_rng(1427)
    vals = list(uniform_draw(rng, 0.1, 1.0, size=2000)) + list(normal_draw(rng, 0.0, 0.3, size=2000))
    digest = hashlib.sha256(np.asarray(vals, dtype=np.float64).tobytes()).hexdigest()[:16]
    assert digest == "24041fe517f66417"


def test_no_bare_uniform_or_normal_draw_in_src():
    """Every uniform/normal draw goes through ``alienbio.infra.draws``."""
    bare = re.compile(r"\.(uniform|normal)\(")
    hits = []
    for root in (REPO / "src", REPO / "catalog"):
        for path in root.rglob("*.py"):
            if path.name == "draws.py":
                continue
            for i, line in enumerate(path.read_text().splitlines(), 1):
                code = line.split("#", 1)[0]
                if bare.search(code) and "X." not in code:
                    hits.append(f"{path.relative_to(REPO)}:{i}: {line.strip()}")
    assert not hits, "use alienbio.infra.draws.uniform_draw / normal_draw:\n" + "\n".join(hits)
