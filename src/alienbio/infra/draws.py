"""Uniform and normal draws that come out the same on every platform.

numpy's ``Generator.uniform`` computes ``low + (high - low) * u`` and
``Generator.normal`` computes ``loc + scale * z`` in compiled C. Where the
compiler contracts that multiply-add into a fused one (clang on arm64 macOS
does; the x86-64 manylinux wheels do not), a quarter of the draws land one
ulp apart, the drafted worlds differ in their last bit, and every record
downstream differs with them — CI on Linux never reproduced a hash pinned on
a Mac (row 1427).

These two functions consume the generator's stream exactly as numpy does
(``random`` / ``standard_normal``, same bits, same order) and form the
result with an exactly rounded fused multiply-add, computed in rationals —
the value the contracted build returns. So the draws are defined once, and
every uniform or normal draw already recorded on a Mac is reproduced bit for
bit everywhere.

``Generator.lognormal`` is ``exp`` of that same contracted normal, so it
carried the same ulp split (and the platform libm ``exp`` is not correctly
rounded either). ``lognormal_draw`` takes ``normal_draw`` and a correctly
rounded ``exp`` computed in ``decimal`` (row 1429). So: ``uniform_draw`` and
``normal_draw`` equal the Mac's ``rng.uniform`` / ``rng.normal`` bit for
bit; ``lognormal_draw`` is platform-exact but is NOT the Mac's
``rng.lognormal`` bit for bit — it differs by 1 ulp on about 0.15 % of draws,
where Apple's ``exp`` is not correctly rounded (row 1430 verifier L7).

The parameters are scalars: an array with a dimension or a ``bytearray``
refuses (numpy would broadcast it), and ``uniform_draw(0, -0.0)`` refuses
as numpy does (its span's sign bit is set). numpy's ``poisson`` and ``exponential`` measured
bit-identical on both platforms and are pinned by
``tests/unit/test_draw_samplers.py``.

Every uniform, normal or lognormal draw in ``src/`` goes through here; a test
refuses a bare ``.uniform(`` / ``.normal(`` / ``.lognormal(`` call on a
generator.
"""

from __future__ import annotations

import math
from decimal import Context, Decimal
from fractions import Fraction
from typing import Any, Optional

import numpy as np


def fused_multiply_add(a: float, b: float, c: float) -> float:
    """``a * b + c`` rounded once, to the nearest double.

    A non-finite operand gives the IEEE result (``inf`` / ``nan``, as numpy's
    draw did); a finite result past the double range rounds to ``±inf``.
    """
    if not (math.isfinite(a) and math.isfinite(b) and math.isfinite(c)):
        return a * b + c
    exact = Fraction(a) * Fraction(b) + Fraction(c)
    try:
        return float(exact)
    except OverflowError:
        return math.inf if exact > 0 else -math.inf


def _real(name: str, value: Any) -> float:
    """``value`` as a float, refusing what numpy refused (a string, a
    non-number) and what numpy would broadcast (an array with a dimension, a
    ``bytearray`` read as its byte values) — these draws are scalar-parameter
    only, so a shape-``(1,)`` array no longer collapses to a scalar draw where
    numpy returned an array (row 1430 verifier L6)."""
    if isinstance(value, (str, bytes, bytearray, memoryview)):
        raise TypeError(f"{name} must be real number, not {type(value).__name__}")
    if isinstance(value, np.ndarray) and value.ndim > 0:
        raise TypeError(f"{name} must be a scalar, not an array of shape {value.shape} (array parameters are not supported)")
    try:
        return float(value)
    except (TypeError, ValueError):
        raise TypeError(f"{name} must be real number, not {type(value).__name__}") from None


_EXP_CONTEXT = Context(prec=40)


def exact_exp(x: float) -> float:
    """``exp(x)`` correctly rounded to the nearest double, the same on every platform.

    Computed to 40 significant digits in ``decimal`` (libmpdec, correctly
    rounded) and rounded once more to a double; outside ``(-1000, 1000)`` the
    double result is ``0.0`` or ``inf`` outright.
    """
    x = float(x)
    if math.isnan(x):
        return math.nan
    if x >= 1000.0:
        return math.inf
    if x <= -1000.0:
        return 0.0
    return float(_EXP_CONTEXT.exp(Decimal(x)))


def _fma_each(scale: float, z: Any, offset: float, size: Optional[Any]) -> Any:
    if size is None:
        return fused_multiply_add(scale, float(z), offset)
    flat = np.asarray(z, dtype=np.float64).ravel()
    out = np.fromiter((fused_multiply_add(scale, float(v), offset) for v in flat), dtype=np.float64, count=flat.size)
    return out.reshape(np.shape(z))


def uniform_draw(rng: np.random.Generator, low: float, high: float, size: Optional[Any] = None) -> Any:
    """``rng.uniform(low, high, size)``, platform-independent (a float when ``size`` is None, else an array)."""
    low, high = _real("uniform_draw: low", low), _real("uniform_draw: high", high)
    span = high - low
    if not np.isfinite(span):
        raise OverflowError(f"uniform_draw: high - low range exceeds valid bounds (low={low!r}, high={high!r})")
    # numpy reads the sign bit: ``uniform(0, -0.0)`` has span ``-0.0`` and refuses.
    if span < 0 or (span == 0.0 and math.copysign(1.0, span) < 0):
        raise ValueError(f"uniform_draw: high - low < 0 (low={low!r}, high={high!r})")
    return _fma_each(span, rng.random(size), low, size)


def normal_draw(rng: np.random.Generator, loc: float, scale: float, size: Optional[Any] = None) -> Any:
    """``rng.normal(loc, scale, size)``, platform-independent (a float when ``size`` is None, else an array)."""
    loc, scale = _real("normal_draw: loc", loc), _real("normal_draw: scale", scale)
    if scale < 0.0 or (scale == 0.0 and math.copysign(1.0, scale) < 0):
        raise ValueError(f"normal_draw: scale < 0 (scale={scale!r})")
    return _fma_each(scale, rng.standard_normal(size), loc, size)


def lognormal_draw(rng: np.random.Generator, mean: float, sigma: float, size: Optional[Any] = None) -> Any:
    """``rng.lognormal(mean, sigma, size)``, platform-independent (a float when ``size`` is None, else an array)."""
    z = normal_draw(rng, mean, sigma, size)
    if size is None:
        return exact_exp(z)
    return np.vectorize(exact_exp, otypes=[np.float64])(z)
