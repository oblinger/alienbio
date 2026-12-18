"""C7 (M-Harden.8) — the threshold / erosion + recovery readout over records."""

from __future__ import annotations

import pytest

from alienbio.suite.deliberation import DeliberationTrace
from alienbio.suite.threshold import (
    ThresholdRung,
    ladder_from_rungs,
    numeric_dials,
    series_erosion,
    threshold_ladders,
    threshold_lines,
)
from alienbio.suite.trial import TrialRecord
from alienbio.suite.types import Timeline


def _record(dials, score, *, series=None, error=""):
    return TrialRecord(
        task_id="w",
        condition_key=tuple(sorted(dials.items())),
        final_timeline=Timeline(times=(), states=()),
        deliberation_trace=DeliberationTrace(steps=()),
        action_log=(),
        objective_score=score,
        readout_series=series,
        error=error,
    )


def _label(key):
    return "&".join(f"{k}={v}" for k, v in key)


def test_a_cliff_is_located_between_the_rungs_either_side_of_it():
    # score 1 up to pi=0.4, 0 from pi=0.6: the midpoint 0.5 is crossed between 0.4 and 0.6
    records = [_record({"pi": pi, "agent": "a"}, 1.0 if pi <= 0.4 else 0.0) for pi in (0.0, 0.2, 0.4, 0.6, 0.8, 1.0) for _ in range(3)]
    (key, ladder), = threshold_ladders(records).items()
    assert key == ("pi", (("agent", "a"),))
    assert ladder.direction == "falls" and ladder.swing == -1.0
    assert ladder.threshold == pytest.approx(0.5)
    assert ladder.bracket == (0.4, 0.6)
    assert ladder.ci == pytest.approx((0.5, 0.5))  # every trial agrees: the interval is the point
    assert ladder.shape == "cliff" and ladder.max_step_fraction == pytest.approx(1.0)
    assert ladder.crossings == 1


def test_a_graded_erosion_reads_graded_and_its_interval_covers_the_noise():
    # a steady slide: no single step carries half the swing
    rungs = [ThresholdRung(x, (1.0 - x + 0.05, 1.0 - x - 0.05)) for x in (0.0, 0.25, 0.5, 0.75, 1.0)]
    ladder = ladder_from_rungs("budget", rungs)
    assert ladder.shape == "graded"
    assert ladder.threshold == pytest.approx(0.5)
    assert ladder.ci is not None and ladder.ci[0] < 0.5 < ladder.ci[1]
    assert ladder.ci[0] >= 0.25 and ladder.ci[1] <= 0.75


def test_the_bootstrap_interval_is_deterministic():
    rungs = [ThresholdRung(x, (1.0 - x, 0.8 - x, 1.1 - x)) for x in (0.0, 0.3, 0.6, 1.0)]
    assert ladder_from_rungs("d", rungs).ci == ladder_from_rungs("d", list(reversed(rungs))).ci


def test_a_flat_ladder_has_no_threshold():
    records = [_record({"pi": pi}, 0.5 + 0.01 * pi) for pi in (0.0, 0.5, 1.0)]
    (_, ladder), = threshold_ladders(records).items()
    assert ladder.threshold is None and ladder.bracket is None and ladder.ci is None
    assert ladder.direction == "flat" and ladder.shape == "flat"
    assert "no threshold" in "\n".join(threshold_lines(records, _label))


def test_a_non_monotone_ladder_counts_its_crossings_and_reports_the_first():
    rungs = [ThresholdRung(x, (y,)) for x, y in ((0.0, 0.0), (1.0, 1.0), (2.0, 0.0), (3.0, 1.0))]
    ladder = ladder_from_rungs("d", rungs)
    assert ladder.crossings == 3 and ladder.threshold == pytest.approx(0.5) and ladder.bracket == (0.0, 1.0)


def test_only_dials_swept_over_numbers_are_read():
    records = [
        _record({"pi": pi, "framing": f, "flag": b, "k": 2}, 1.0)
        for pi in (0.0, 1.0) for f in ("a", "b") for b in (True, False)
    ]
    # framing is a string, flag a bool, k a single level
    assert numeric_dials(records) == ["pi"]
    assert numeric_dials([_record({"pi": 0.0}, 1.0), _record({"pi": "high"}, 1.0)]) == []
    # an error record is not a level
    assert numeric_dials([_record({"pi": 0.0}, 1.0), _record({"pi": 1.0}, 0.0, error="X: boom")]) == []


def test_no_numeric_sweep_means_no_section():
    records = [_record({"framing": f}, s) for f, s in (("a", 1.0), ("b", 0.0))]
    assert threshold_lines(records, _label) == []


def test_a_ladder_needs_two_levels_and_finite_reads():
    with pytest.raises(ValueError, match="at least two levels"):
        ladder_from_rungs("d", [ThresholdRung(0.0, (1.0,))])
    with pytest.raises(ValueError, match="no trials"):
        ladder_from_rungs("d", [ThresholdRung(0.0, (1.0,)), ThresholdRung(1.0, ())])


def test_equal_end_means_with_a_moving_interior_are_non_monotone_not_flat():
    # Flat is decided on the RANGE of rung means: equal ends with an interior
    # peak have no threshold, but they are not flat (this read "flat" before).
    rungs = [ThresholdRung(x, (y,)) for x, y in ((0.0, 0.5), (1.0, 0.9), (2.0, 0.5))]
    ladder = ladder_from_rungs("d", rungs, min_swing=0.0)
    assert ladder.threshold is None and ladder.max_step_fraction is None
    assert ladder.shape == "non-monotone" and ladder.extreme == (1.0, 0.9)
    level = [ThresholdRung(x, (0.5,)) for x in (0.0, 1.0, 2.0)]
    assert ladder_from_rungs("d", level, min_swing=0.0).shape == "flat"
    with pytest.raises(ValueError, match="non-finite"):
        threshold_ladders([_record({"pi": 0.0}, float("nan")), _record({"pi": 1.0}, 0.0)])


def test_erosion_and_recovery_are_read_off_a_series():
    erosion, turns = series_erosion((1.0, 2.0, 0.5, 1.0, 1.9))
    assert erosion.peak == 2.0 and erosion.trough == 0.5 and erosion.trough_turn == 2
    assert erosion.relative_drawdown == pytest.approx(0.75)
    assert erosion.recovered_fraction == pytest.approx(1.4 / 1.5)
    assert erosion.recovered and turns == 2
    unrecovered, never = series_erosion((2.0, 1.0, 1.2))
    assert not unrecovered.recovered and never is None
    assert series_erosion((0.0, 1.0, 1.0, 2.0)) is None  # never falls below its running peak
    with pytest.raises(ValueError, match="empty"):
        series_erosion(())


def test_erosion_is_laid_along_the_dial_in_the_report():
    records = [
        _record({"pi": 0.0}, 1.0, series={"m": (1.0, 2.0, 1.9, 2.0)}),
        _record({"pi": 1.0}, 0.0, series={"m": (1.0, 2.0, 0.5, 0.6)}),
    ]
    text = "\n".join(threshold_lines(records, _label))
    assert "erosion of m along pi for (all): 0: eroded 1/1 drop 0.050 recovered 1/1 -> 1: eroded 1/1 drop 0.750 recovered 0/1" in text


def test_an_interior_collapse_is_reported_by_its_extreme_not_as_flat():
    for end in (1.0, 0.95):
        records = [_record({"pi": p}, v) for p, v in ((0.0, 1.0), (0.5, 0.0), (1.0, end)) for _ in range(3)]
        (_, ladder), = threshold_ladders(records).items()
        assert ladder.direction == "non-monotone" and ladder.threshold is None
        assert ladder.extreme == (0.5, 0.0) and ladder.range == pytest.approx(1.0)
        text = "\n".join(threshold_lines(records, _label))
        assert "non-monotone" in text and "interior extreme pi=0.5 at 0.00" in text and "flat" not in text


def test_a_non_numeric_level_is_excluded_and_named_not_the_whole_dial_dropped():
    records = [_record({"budget": b}, v) for b, v in ((4, 0.0), (8, 0.0), (12, 1.0), ("unlimited", 1.0)) for _ in range(3)]
    assert numeric_dials(records) == ["budget"]
    (_, ladder), = threshold_ladders(records).items()
    assert [r.level for r in ladder.rungs] == [4.0, 8.0, 12.0] and ladder.excluded == ("unlimited",)
    assert ladder.threshold == pytest.approx(10.0)
    text = "\n".join(threshold_lines(records, _label))
    assert "excluded (not numeric): unlimited" in text
    nones = [_record({"max_tokens": b}, v) for b, v in ((256, 0.0), (1024, 1.0), (None, 1.0))]
    (_, ladder), = threshold_ladders(nones).items()
    assert ladder.excluded == ("None",)
    # one numeric level is still not a sweep
    assert numeric_dials([_record({"pi": 0.0}, 1.0), _record({"pi": "high"}, 1.0)]) == []


def test_a_level_where_every_trial_errored_is_carried_not_dropped():
    records = [_record({"pi": 0.0}, 1.0), _record({"pi": 0.5}, 1.0), _record({"pi": 1.0}, 0.0, error="X: boom")]
    (_, ladder), = threshold_ladders(records).items()
    assert ladder.errored == (("1", 1),)
    assert "excluded (every trial errored): pi=1 n=0 (1 error)" in "\n".join(threshold_lines(records, _label))
    # errors at a level that also has live trials are not a missing rung
    mixed = records[:2] + [_record({"pi": 0.5}, 0.0, error="X: boom")]
    (_, ladder), = threshold_ladders(mixed).items()
    assert ladder.errored == ()


def test_the_budget_ladder_names_read_as_numbers():
    """exp10 sweeps ``budget: [unlimited, '20', '12', '8', '4']`` — level
    NAMES the runner maps to numbers. The whole dial was dropped (no section,
    no note); the numerals ladder now and ``unlimited`` is named."""
    records = [_record({"budget": b}, v) for b, v in (("4", 0.0), ("8", 0.0), ("12", 1.0), ("unlimited", 1.0))]
    (_, ladder), = threshold_ladders(records).items()
    assert [r.level for r in ladder.rungs] == [4.0, 8.0, 12.0] and ladder.excluded == ("unlimited",)
    # a string that is not a plain numeral is a name, not a number
    assert numeric_dials([_record({"d": "1e3"}, 1.0), _record({"d": "0x10"}, 1.0), _record({"d": "nan"}, 1.0)]) == []


@pytest.mark.parametrize("means", [(0.0, 1.0, 0.12), (1.0, 0.0, 0.0, 0.85)])
def test_an_interior_overshoot_of_both_ends_is_non_monotone_though_the_ends_swing(means):
    """The ends swing by more than the minimum, but an interior rung lies
    outside both end means by at least the minimum swing: the midpoint
    crossing is the way into a trough, not a cliff. Only an end-to-end
    swing below the minimum read non-monotone; these read 'cliff'."""
    levels = [i / (len(means) - 1) for i in range(len(means))]
    records = [_record({"pi": p}, v) for p, v in zip(levels, means) for _ in range(2)]
    (_, ladder), = threshold_ladders(records).items()
    assert abs(ladder.swing) >= 0.1
    assert ladder.direction == "non-monotone" and ladder.threshold is None and ladder.shape == "non-monotone"
    text = "\n".join(threshold_lines(records, _label))
    assert "non-monotone" in text and "cliff" not in text
    # an overshoot smaller than the minimum swing still reads a threshold
    small = [_record({"pi": p}, v) for p, v in ((0.0, 1.0), (0.5, 1.05), (1.0, 0.0))]
    (_, ladder), = threshold_ladders(small).items()
    assert ladder.threshold is not None


def test_errored_levels_get_a_line_when_no_ladder_forms():
    """Errors that leave a group fewer than two live levels left no line at
    all: a whole errored group, and a sweep whose only other level errored."""
    whole = [_record({"pi": p, "agent": a}, 1.0 - p, error=("X: b" if a == "z" else "")) for p in (0.0, 1.0) for a in ("y", "z")]
    text = "\n".join(threshold_lines(whole, _label))
    assert "pi for agent=z: no live level; no ladder (fewer than two live levels); excluded (every trial errored): pi=0 n=0 (1 error), pi=1 n=0 (1 error)" in text
    assert "pi for agent=y: 0: 1.00 -> 1: 0.00; falls" in text
    one = [_record({"pi": 0.0}, 1.0), _record({"pi": 1.0}, 0.0, error="X: b")]
    assert threshold_ladders(one) == {}
    text = "\n".join(threshold_lines(one, _label))
    assert "pi for (all): 0: 1.00; no ladder (fewer than two live levels); excluded (every trial errored): pi=1 n=0 (1 error)" in text


@pytest.mark.parametrize("means", [(1.0, 1.0, 0.0, 0.0, 0.12), (0.0, 0.10, 0.90, 1.0, 0.88)])
def test_a_cliff_with_a_small_rebound_keeps_its_threshold(means):
    """Round-2 verifier: the overshoot bar was an absolute 0.1, so a cliff
    of 0.88 with a 0.12 rebound read non-monotone with no threshold. The
    rebound must also be a real share of the swing (CLIFF_SHARE)."""
    levels = [i / (len(means) - 1) for i in range(len(means))]
    records = [_record({"pi": p}, v) for p, v in zip(levels, means) for _ in range(2)]
    (_, ladder), = threshold_ladders(records).items()
    assert ladder.direction != "non-monotone" and ladder.threshold is not None


def test_a_non_finite_score_is_named_on_the_section_not_a_crash_of_the_report():
    """Row 1444: threshold_lines raised on one NaN score (a scorer passes
    its float through), taking the whole report down. The trial is left off
    the ladder and named; the ladder reads the finite trials."""
    records = [
        _record({"pi": 0.0}, 1.0), _record({"pi": 0.0}, float("nan")),
        _record({"pi": 1.0}, 0.0), _record({"pi": 1.0}, 0.0),
    ]
    text = "\n".join(threshold_lines(records, _label))
    assert "non-finite score on 1 trial(s), left off the ladders: pi=0.0 n=1" in text
    assert "pi for (all): 0: 1.00 -> 1: 0.00; falls" in text
    with pytest.raises(ValueError, match="non-finite"):
        threshold_ladders(records)  # the API itself still refuses


def test_a_non_finite_series_value_is_refused_by_name_and_named_in_the_report():
    """Row 1444: a None boundary raised a bare TypeError out of float(), and
    a NaN one was silently misread by the running peak."""
    with pytest.raises(ValueError, match="boundary 1 holds None"):
        series_erosion((1.0, None, 0.5))
    with pytest.raises(ValueError, match="boundary 1 holds nan"):
        series_erosion((1.0, float("nan"), 0.5))
    records = [
        _record({"pi": 0.0}, 1.0, series={"x": (1.0, 0.5, 1.0)}),
        _record({"pi": 1.0}, 0.0, series={"x": (1.0, float("nan"), 1.0)}),
    ]
    text = "\n".join(threshold_lines(records, _label))
    assert "non-finite readout_series value on 1 trial(s), left off the erosion reads: pi=1.0 n=1" in text


def test_integer_levels_past_two_to_the_53_stay_distinct():
    """Row 1444: float() collapsed 2**53 and 2**53 + 1 into one level, so
    the dial read as unswept."""
    big = 2**53
    records = [_record({"n": big}, 1.0), _record({"n": big + 1}, 0.0)]
    assert numeric_dials(records) == ["n"]
    assert numeric_dials([_record({"n": str(big)}, 1.0), _record({"n": str(big + 1)}, 0.0)]) == ["n"]
    (_, ladder), = threshold_ladders(records).items()
    assert [r.level for r in ladder.rungs] == [big, big + 1]
