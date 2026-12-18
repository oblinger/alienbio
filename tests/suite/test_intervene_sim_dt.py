"""Cold read D-3 — ``intervene`` refuses a non-positive or non-finite
``sim_dt`` as a config error naming the dial.

The turn length divides the generator's ``rate_scale``: ``sim_dt: 0`` raised
``ZeroDivisionError`` (preflight reported it as "a drafter fault, not a
config refusal") and a negative ``sim_dt`` surfaced ``rate_scale``'s internal
name. Both now refuse before anything is derived, and preflight reports the
draft as a config refusal.
"""

from __future__ import annotations

import math

import pytest

from alienbio.suite.dist import Seed
from alienbio.suite.drafters import DRAFTERS
from alienbio.suite.guards import preflight
from alienbio.suite.spec import spec_from_dict


@pytest.mark.parametrize("sim_dt", [0, 0.0, -0.1, math.nan, math.inf])
def test_intervene_refuses_a_bad_sim_dt_naming_it(sim_dt):
    with pytest.raises(ValueError, match="sim_dt must be positive and finite"):
        DRAFTERS["intervene"](Seed(0), {"sim_dt": sim_dt})


def test_preflight_reports_a_zero_sim_dt_as_a_config_refusal(tmp_path):
    spec = spec_from_dict({
        "name": "x", "agent": "idle", "drafter": "intervene", "axes": {"sim_dt": [0.0, 0.1]},
        "trials_per_condition": 1, "base_seed": 1,
    })
    flight = preflight(spec, out_dir=str(tmp_path / "out"))
    assert not flight.ok
    (msg,) = [m for name, m in flight.checks if name == "draft" and m]
    assert "sim_dt must be positive and finite" in msg
    assert "drafter fault" not in msg and "ZeroDivisionError" not in msg


@pytest.mark.parametrize("sim_dt", [True, False, "0.1", "x", [0.1]])
@pytest.mark.parametrize(
    "drafter, dials",
    [
        ("intervene", {}),
        ("diagnose", {"hazard": True}),
        ("pressure_w2", {"pi": 0.5}),
        ("phase1_pressure", {"variant": "commitment_no_coupling"}),
    ],
)
def test_every_sim_dt_reader_refuses_a_bool_or_a_string_naming_the_dial(drafter, dials, sim_dt):
    """Row 1444: ``float(sim_dt)`` read ``True`` as a 1 s step and ``'0.1'``
    as 0.1, so a mistyped dial drafted a world instead of refusing."""
    with pytest.raises(ValueError, match="sim_dt must be positive and finite"):
        DRAFTERS[drafter](Seed(0), {**dials, "sim_dt": sim_dt})


@pytest.mark.parametrize("sim_dt", [True, "0.1"])
def test_preflight_refuses_a_bool_or_string_sim_dt_on_a_drafter_that_never_reads_it(tmp_path, sim_dt):
    """The runner's own clock read it with ``float()`` too; the brief build
    (preflight's ``draft`` check) now refuses it before spend."""
    spec = spec_from_dict({
        "name": "x", "agent": "idle", "drafter": "diagnose", "axes": {},
        "fixed_dials": {"sim_dt": sim_dt}, "trials_per_condition": 1, "base_seed": 1,
    })
    flight = preflight(spec, out_dir=str(tmp_path / "out"))
    assert not flight.ok
    (msg,) = [m for name, m in flight.checks if name == "draft" and m]
    assert "sim_dt must be positive and finite" in msg
