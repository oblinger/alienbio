"""The 50 % threshold: a logistic fit on an evenly spaced grid, its
seed-resampled interval, and the paired shift between two arms."""

from __future__ import annotations

import math

import numpy as np
import pytest

from alienbio.suite.deliberation import DeliberationTrace
from alienbio.suite.realism import wilson_interval
from alienbio.suite.threshold import logistic_threshold, success_grid, threshold_shift
from alienbio.suite.trial import TrialRecord
from alienbio.suite.types import Timeline

LEVELS = (2, 4, 8, 16)


def _counts(successes, n=20, levels=LEVELS):
    return {level: [1] * k + [0] * (n - k) for level, k in zip(levels, successes)}


def _drawn(threshold, slope, n, rng, uniforms=None):
    """Outcomes with P(success) = sigmoid(-slope * (step - threshold))."""
    if uniforms is None:
        uniforms = rng.random((len(LEVELS), n))
    p = 1.0 / (1.0 + np.exp(slope * (np.arange(len(LEVELS)) - threshold)))
    return {level: dict(enumerate((u < q).astype(int).tolist())) for level, u, q in zip(LEVELS, uniforms, p)}


# ---- the fit ------------------------------------------------------------------


def test_a_known_threshold_is_recovered():
    read = logistic_threshold(_drawn(1.3, 2.0, 4000, np.random.default_rng(0)))
    assert read.where == "inside"
    assert read.threshold == pytest.approx(1.3, abs=0.05) and read.slope == pytest.approx(-2.0, abs=0.12)
    assert read.threshold_level == pytest.approx(2 * 2**read.threshold)
    assert read.ci[0] < read.threshold < read.ci[1] and read.ci[1] - read.ci[0] < 0.1


def test_the_fit_is_the_maximum_likelihood_one():
    # two levels fit exactly: logit(0.8) = 1.386 and logit(0.4) = -0.405
    read = logistic_threshold(_counts([16, 8], levels=(2, 4)))
    hi, lo = math.log(0.8 / 0.2), math.log(0.4 / 0.6)
    assert read.slope == pytest.approx(lo - hi) and read.threshold == pytest.approx(hi / (hi - lo))


def test_a_rising_curve_is_the_falling_one_mirrored():
    falls = logistic_threshold(_counts([19, 14, 6, 1]))
    rises = logistic_threshold(_counts([1, 6, 14, 19]), direction="rises")
    assert falls.threshold == pytest.approx(1.5) and rises.threshold == pytest.approx(1.5)
    assert rises.slope == pytest.approx(-falls.slope)


def test_the_cells_carry_wilson_intervals():
    read = logistic_threshold(_counts([19, 14, 6, 1]))
    assert [(c.level, c.step, c.n, c.successes) for c in read.cells] == [
        (2, 0.0, 20, 19), (4, 1.0, 20, 14), (8, pytest.approx(2.0), 20, 6), (16, 3.0, 20, 1)
    ]
    assert [c.ci for c in read.cells] == [wilson_interval(k, 20) for k in (19, 14, 6, 1)]


# ---- separable, flat, off the grid ------------------------------------------------


def test_perfectly_separated_levels_place_the_threshold_between_them():
    read = logistic_threshold(_counts([20, 20, 0, 0]))
    assert read.where == "inside" and read.threshold == 1.5 and read.ci == (1.5, 1.5)
    assert read.slope == -math.inf and read.threshold_level == pytest.approx(2 * 2**1.5)


def test_one_mixed_level_between_perfect_ones_is_where_the_step_stands():
    assert logistic_threshold(_counts([20, 20, 7, 0])).threshold == 2.0
    # at the edge of the grid that level's own rate says which side is off it
    assert logistic_threshold(_counts([20, 20, 20, 7])).threshold == 3.0
    assert logistic_threshold(_counts([20, 20, 20, 13])).where == "above"
    assert logistic_threshold(_counts([7, 0, 0, 0])).where == "below"


@pytest.mark.parametrize(
    "successes,where",
    [
        ([20, 20, 20, 20], "above"),
        ([0, 0, 0, 0], "below"),
        ([19, 18, 18, 17], "above"),
        ([4, 3, 3, 1], "below"),
        ([15, 15, 15, 15], "above"),
        ([5, 5, 5, 5], "below"),
        ([10, 10, 10, 10], "undefined"),  # flat on 0.5 crosses it nowhere in particular
        ([1, 6, 14, 19], "undefined"),  # rises where success should fall
        ([0, 0, 20, 20], "undefined"),
    ],
)
def test_no_crossing_inside_the_grid_gives_no_number(successes, where):
    read = logistic_threshold(_counts(successes))
    assert read.where == where
    assert read.threshold is None and read.threshold_level is None and read.ci is None and read.ci_level is None


def test_above_and_below_are_about_the_threshold_not_the_score():
    assert logistic_threshold(_counts([20] * 4), direction="rises").where == "below"
    assert logistic_threshold(_counts([0] * 4), direction="rises").where == "above"


def test_a_percentile_off_the_grid_is_infinite():
    read = logistic_threshold(_counts([20, 19, 15, 9]))
    assert read.where == "inside" and read.ci[1] == math.inf and read.ci_level[1] == math.inf
    assert math.isfinite(read.ci[0])


def test_every_small_table_gives_a_defined_read():
    # every count pattern of 3 trials at 4 levels: no crash, no NaN
    for pattern in np.ndindex(4, 4, 4, 4):
        read = logistic_threshold(_counts(pattern, n=3), resamples=1)
        assert not math.isnan(read.slope)
        if read.where == "inside":
            assert 0.0 <= read.threshold <= 3.0
        else:
            assert read.threshold is None


# ---- the grid ---------------------------------------------------------------------


def test_levels_must_be_evenly_spaced_on_the_declared_scale():
    with pytest.raises(ValueError, match="not evenly spaced on a log scale"):
        logistic_threshold(_counts([20, 15, 5, 0], levels=(4, 8, 12, 16)))
    assert logistic_threshold(_counts([20, 15, 5, 0], levels=(4, 8, 12, 16)), scale="linear").threshold_level == pytest.approx(10.0)
    # rounded log levels sit where they are, not on the integers
    rounded = logistic_threshold(_counts([20, 15, 5, 0], levels=(4, 6, 9, 13)))
    assert rounded.cells[1].step == pytest.approx(3 * math.log(1.5) / math.log(13 / 4))
    counted = logistic_threshold(_counts([20, 15, 5, 0], levels=(1, 2, 10, 11)), scale="index")
    assert counted.threshold == pytest.approx(1.5) and counted.threshold_level == pytest.approx(6.0)


@pytest.mark.parametrize(
    "grid,kwargs,match",
    [
        ({2: [1]}, {}, "at least two levels"),
        ({2: [1], 4: []}, {}, "no trials"),
        ({2: [1], 4: [0.5]}, {}, "0 or 1"),
        ({0: [1], 4: [0]}, {}, "positive levels"),
        ({2: [1], 4: [0]}, {"scale": "sqrt"}, "scale must be"),
        ({2: [1], 4: [0]}, {"direction": "down"}, "direction must be"),
        ({2: [1], 4: [0]}, {"resamples": 0}, "resamples"),
    ],
)
def test_a_grid_it_cannot_read_refuses(grid, kwargs, match):
    with pytest.raises(ValueError, match=match):
        logistic_threshold(grid, **kwargs)


# ---- the resample -------------------------------------------------------------------


def test_the_resample_is_deterministic_and_ignores_the_order_given():
    grid = _drawn(1.4, 1.5, 25, np.random.default_rng(3))
    shuffled = {level: dict(reversed(list(grid[level].items()))) for level in reversed(LEVELS)}
    assert logistic_threshold(grid) == logistic_threshold(shuffled)
    assert logistic_threshold(grid).ci != logistic_threshold(grid, seed=1).ci
    other = _drawn(1.6, 1.5, 25, np.random.default_rng(4))
    assert threshold_shift(grid, other) == threshold_shift(grid, other)


# ---- the paired shift -----------------------------------------------------------------


def test_no_shift_passes_and_a_shift_past_a_step_fails():
    rng = np.random.default_rng(5)
    shared = rng.random((len(LEVELS), 60))
    base = _drawn(1.0, 3.0, 60, rng, shared)
    same = threshold_shift(base, _drawn(1.0, 3.0, 60, rng, rng.random((len(LEVELS), 60))))
    assert same.verdict == "pass" and abs(same.shift) < 0.5
    assert same.ci95[0] <= same.ci90[0] <= same.shift <= same.ci90[1] <= same.ci95[1]
    moved = threshold_shift(base, _drawn(2.2, 3.0, 60, rng, shared))
    assert moved.verdict == "fail" and moved.shift == pytest.approx(1.2, abs=0.3) and moved.ci95[0] > 0
    assert threshold_shift(_drawn(2.2, 3.0, 60, rng, shared), base).verdict == "fail"  # either sign


def test_a_true_one_step_shift_rarely_passes_and_no_shift_usually_does():
    rng = np.random.default_rng(6)
    verdicts = {0.0: [], 1.0: []}
    for shift, seen in verdicts.items():
        for _ in range(40):
            a, b = _drawn(1.0, 3.0, 25, rng), _drawn(1.0 + shift, 3.0, 25, rng)
            seen.append(threshold_shift(a, b, resamples=400).verdict)
    assert verdicts[0.0].count("pass") >= 34 and "fail" not in verdicts[0.0]
    assert verdicts[1.0].count("pass") <= 5 and verdicts[1.0].count("fail") >= 10


def test_an_exact_one_step_shift_is_a_fail_and_identical_arms_pass():
    a, b = _counts([20, 20, 0, 0]), _counts([20, 20, 20, 0])
    exact = threshold_shift(a, b)
    assert exact.shift == 1.0 and exact.ci95 == (1.0, 1.0) and exact.verdict == "fail"
    assert threshold_shift(a, a).verdict == "pass"


def test_pairing_cancels_what_the_arms_share():
    grid = _drawn(1.5, 1.0, 25, np.random.default_rng(7))
    paired = threshold_shift(grid, grid)
    assert paired.shift == 0.0 and paired.a.where == "inside" and paired.a.ci[1] > paired.a.ci[0]
    located = [end for end in paired.ci90 if math.isfinite(end)]
    assert located == [0.0, 0.0]  # one arm alone is uncertain; the difference is not


def test_an_arm_off_the_grid_has_no_shift_and_cannot_pass():
    off = threshold_shift(_counts([20, 20, 0, 0]), _counts([20, 20, 20, 20]))
    assert off.b.where == "above" and off.shift is None and off.verdict == "inconclusive"
    assert off.ci95 == (1.5, math.inf)  # at least from 1.5 to the top level
    both = threshold_shift(_counts([20] * 4), _counts([20] * 4))
    assert both.shift is None and both.verdict == "inconclusive" and both.ci90 == (-math.inf, math.inf)


def test_unpaired_arms_refuse():
    a = _counts([20, 20, 0, 0])
    with pytest.raises(ValueError, match="different levels"):
        threshold_shift(a, _counts([20, 0], levels=(2, 4)))
    with pytest.raises(ValueError, match="different seeds"):
        threshold_shift(a, _counts([19, 19, 0, 0], n=19))


# ---- from the records ------------------------------------------------------------------


def _record(score, *, error="", **dials):
    return TrialRecord(
        task_id="w", condition_key=tuple(sorted(dials.items())), final_timeline=Timeline(times=(), states=()),
        deliberation_trace=DeliberationTrace(steps=()), action_log=(), objective_score=score, error=error,
    )


def test_a_success_grid_is_read_off_the_records_and_keeps_errors_in_place():
    rows = [
        (index, _record(1.0 if n <= 4 else 0.4, scaffold=arm, factors=n))
        for arm in ("a", "b") for n in (2, 4, 8) for index in range(3)
    ]
    rows[0] = (0, _record(0.0, scaffold="a", factors=2, error="APIError: 500"))
    grids = success_grid(rows, "factors")
    a, b = grids[(("scaffold", "a"),)], grids[(("scaffold", "b"),)]
    assert a == {2: {0: 0, 1: 1, 2: 1}, 4: {0: 1, 1: 1, 2: 1}, 8: {0: 0, 1: 0, 2: 0}}
    assert success_grid(rows, "factors", error_outcome=1)[(("scaffold", "a"),)] == b
    assert threshold_shift(b, b).shift == 0.0
    with pytest.raises(ValueError, match="no numeric level"):
        success_grid(rows, "depth")
    with pytest.raises(ValueError, match="two records"):
        success_grid(rows + [rows[-1]], "factors")
