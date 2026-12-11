"""Platform-independent uniform and normal draws (row 1427).

numpy's ``uniform``/``normal`` fuse their multiply-add on arm64 macOS and not
on x86-64 Linux, so a quarter of the draws differed by an ulp across the two
and no golden pinned on a Mac held in CI. ``alienbio.infra.draws`` defines the
draw once — numpy's stream, an exactly rounded fused multiply-add.
"""

from __future__ import annotations

import hashlib
import math
import re
from fractions import Fraction
from pathlib import Path

import numpy as np
import pytest

from alienbio.infra.draws import exact_exp, fused_multiply_add, lognormal_draw, normal_draw, uniform_draw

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


def test_exact_exp_rounds_correctly_where_apple_libm_does_not():
    # both sit within 0.003 ulp of a midpoint; macOS libm exp rounds them the wrong way (row 1429)
    assert exact_exp(0.5239564047596631) == float.fromhex("0x1.b04e5b121846ep+0")
    assert exact_exp(0.2743231674916875) == float.fromhex("0x1.50cdc6dfd6286p+0")
    assert exact_exp(0.0) == 1.0 and exact_exp(-1e4) == 0.0 and exact_exp(1e4) == math.inf
    assert math.isnan(exact_exp(math.nan))
    assert exact_exp(709.78) == math.exp(709.78) and exact_exp(-745.0) == math.exp(-745.0)


def test_lognormal_draw_reads_numpys_stream():
    a, b = np.random.default_rng(13), np.random.default_rng(13)
    got = lognormal_draw(a, 0.7, 0.4, size=300)
    z = b.standard_normal(300)
    assert got.shape == (300,)
    assert all(g == exact_exp(_exact(0.4, float(x), 0.7)) for g, x in zip(got, z))
    assert a.random() == b.random()
    assert isinstance(lognormal_draw(np.random.default_rng(3), 0.0, 1.0), float)


@pytest.mark.parametrize("low,high,exc,msg", [
    (1.0, 0.1, ValueError, "high - low < 0"),
    ("0.1", "1", TypeError, "must be real number, not str"),
    (0.1, None, TypeError, "must be real number, not NoneType"),
    (0.0, math.inf, OverflowError, "exceeds valid bounds"),
    (math.nan, 1.0, OverflowError, "exceeds valid bounds"),
    # row 1430 verifier L6 — numpy reads the span's sign bit
    (0, -0.0, ValueError, "high - low < 0"),
    (np.float64(1.0) - 1.0, -0.0, ValueError, "high - low < 0"),
    # numpy broadcasts these; the scalar draws refuse rather than collapse them
    (bytearray(b"1"), 2, TypeError, "must be real number, not bytearray"),
    (np.array([1.0]), 2, TypeError, r"must be a scalar, not an array of shape \(1,\)"),
])
def test_uniform_draw_refuses_what_numpy_refused(low, high, exc, msg):
    with pytest.raises(exc, match=msg):
        uniform_draw(np.random.default_rng(0), low, high)


def test_uniform_draw_accepts_a_positive_zero_span_like_numpy():
    assert uniform_draw(np.random.default_rng(0), -0.0, 0) == np.random.default_rng(0).uniform(-0.0, 0)


def test_normal_draw_matches_numpy_on_edge_arguments():
    rng = lambda: np.random.default_rng(0)  # noqa: E731
    for scale in (-0.0, -1.0):
        with pytest.raises(ValueError, match="scale < 0"):
            normal_draw(rng(), 1.0, scale)
    with pytest.raises(TypeError, match="must be real number, not str"):
        normal_draw(rng(), "1", 1.0)
    assert normal_draw(rng(), 0.0, math.inf) == math.inf  # z(seed 0) > 0
    assert math.isnan(normal_draw(rng(), math.nan, 1.0))
    assert math.isnan(normal_draw(rng(), 0.0, math.nan))
    # a finite result past the double range rounds to inf, as numpy's does
    assert normal_draw(rng(), 1.7e308, 1.7e308) == math.inf
    assert normal_draw(rng(), 0.0, 1.7e308) == _exact(1.7e308, float(rng().standard_normal()), 0.0)


def test_suite_and_spec_call_sites_refuse_reversed_bounds():
    from alienbio.spec_lang import builtins as B
    from alienbio.suite.dist import Normal, Seed, Uniform

    with pytest.raises(ValueError, match="high - low < 0"):
        Uniform(2.0, 1.0).sample(Seed(7))
    with pytest.raises(ValueError, match="high - low < 0"):
        B.uniform(5, 1, ctx=type("C", (), {"rng": np.random.default_rng(0)})())
    with pytest.raises(ValueError, match="scale < 0"):
        Normal(1.0, -0.0).sample(Seed(7))
    assert Normal(0.0, math.inf).sample(Seed(7)) in (math.inf, -math.inf)


def test_draws_are_pinned_across_platforms():
    """One hash, the same on the dev Mac and the Linux CI runner."""
    rng = np.random.default_rng(1427)
    vals = list(uniform_draw(rng, 0.1, 1.0, size=2000)) + list(normal_draw(rng, 0.0, 0.3, size=2000))
    digest = hashlib.sha256(np.asarray(vals, dtype=np.float64).tobytes()).hexdigest()[:16]
    assert digest == "24041fe517f66417"


def test_no_bare_uniform_or_normal_draw_in_src():
    """Every uniform/normal/lognormal draw goes through ``alienbio.infra.draws``."""
    bare = re.compile(r"\.(uniform|normal|lognormal)\(")
    hits = []
    for root in (REPO / "src", REPO / "catalog"):
        for path in root.rglob("*.py"):
            if path.name == "draws.py":
                continue
            for i, line in enumerate(path.read_text().splitlines(), 1):
                code = line.split("#", 1)[0]
                if bare.search(code) and "X." not in code:
                    hits.append(f"{path.relative_to(REPO)}:{i}: {line.strip()}")
    assert not hits, "use alienbio.infra.draws.uniform_draw / normal_draw / lognormal_draw:\n" + "\n".join(hits)
