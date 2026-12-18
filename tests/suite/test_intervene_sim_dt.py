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
