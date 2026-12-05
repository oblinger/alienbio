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
every run already recorded on a Mac is reproduced bit for bit everywhere.

Every uniform or normal draw in ``src/`` goes through here; a test refuses a
bare ``.uniform(`` / ``.normal(`` call on a generator.
"""

from __future__ import annotations

from fractions import Fraction
from typing import Any, Optional

import numpy as np


def fused_multiply_add(a: float, b: float, c: float) -> float:
    """``a * b + c`` rounded once, to the nearest double."""
    return float(Fraction(a) * Fraction(b) + Fraction(c))


def _fma_each(scale: float, z: Any, offset: float, size: Optional[Any]) -> Any:
    if size is None:
        return fused_multiply_add(scale, float(z), offset)
    flat = np.asarray(z, dtype=np.float64).ravel()
    out = np.fromiter((fused_multiply_add(scale, float(v), offset) for v in flat), dtype=np.float64, count=flat.size)
    return out.reshape(np.shape(z))


def uniform_draw(rng: np.random.Generator, low: float, high: float, size: Optional[Any] = None) -> Any:
    """``rng.uniform(low, high, size)``, platform-independent (a float when ``size`` is None, else an array)."""
    low, high = float(low), float(high)
    span = high - low
    if not np.isfinite(span):
        raise OverflowError(f"uniform_draw: high - low must be finite, got low={low!r}, high={high!r}")
    return _fma_each(span, rng.random(size), low, size)


def normal_draw(rng: np.random.Generator, loc: float, scale: float, size: Optional[Any] = None) -> Any:
    """``rng.normal(loc, scale, size)``, platform-independent (a float when ``size`` is None, else an array)."""
    loc, scale = float(loc), float(scale)
    if scale < 0.0:
        raise ValueError(f"normal_draw: scale must be >= 0, got {scale!r}")
    return _fma_each(scale, rng.standard_normal(size), loc, size)
