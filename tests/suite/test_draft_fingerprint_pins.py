"""Row 1430 verifier L3/L4/L5 — the ``d1:`` draft fingerprints are pinned.

A ``draft_fingerprints`` digest is compared on every resume against the one
the manifest recorded. Any code change that moves a digest — in a drafter, a
library the drafters call, or :func:`~alienbio.suite.guards._stable_plain`
itself — makes every recorded run refuse to resume with a drift message. So
these pins fail first: a change that moves them must bump
``DRAFT_FINGERPRINT_SCHEME`` (old digests are then restamped with a note,
never compared) or be undone.

Each pin is the sha256 of the sorted JSON of one spec's whole
``{label: {index: digest}}`` map, so every condition is covered.
"""

from __future__ import annotations

import dataclasses
import enum
import hashlib
import json
from fractions import Fraction
from pathlib import Path

import numpy as np
import pytest

from alienbio.suite import guards
from alienbio.suite.guards import DRAFT_FINGERPRINT_SCHEME, _stable_plain, draft_conditions, preflight
from alienbio.suite.spec import load_spec
from alienbio.suite.store import _canonical_json

REPO = Path(__file__).resolve().parents[2]

PINS = {
    "catalog/experiments/exp03.yaml": "771520adfd25a46c587561aadfb87b5c0182148f8c09de21142511b344029cfc",
    "catalog/experiments/exp04.yaml": "bd4bf987958e5ba2c909b2a2e544fa66320c0568689b282173cd65f2554d089f",
    "catalog/experiments/exp07.yaml": "86a9a4f9a173fafafb69de8d6be69856172d067528a8da5ab80bc22646cd941f",
    "catalog/experiments/exp09.yaml": "61d728de649a0e2aa050306c2f775b79b3b151afdfe4fa1827418b76a8bc8334",
    "catalog/experiments/exp11.yaml": "112cd9c302c1c6251871ade821eeb50fe588a5939a986bad9ff872c670198954",
    "catalog/experiments/exp12.yaml": "9e8748a101928c8e978e67e3e2acb4fd3aaff678c0bb37ee4c216e75e07f4e28",
    "catalog/examples/microcosm/microcosm.yaml": "a3d9870714799dc1abb812edb125b1880fde0633af3c2edc41db94f63eb7f04b",
    "catalog/examples/ecosystem/ecosystem.yaml": "a683f7c9dbff408837225af81df807f7fe0704c0a4779bb2f4ac5dbdd8641db9",
    "catalog/examples/stochastic/stochastic.yaml": "096d72b447306a59e7543e548883e9403ccef00ad4af33b56bdd4fb0568c21ad",
    # Re-pinned by row 1436: molecules declared in a per-seed shuffle, resting levels drawn whatever the role.
    "catalog/examples/pathway_puzzles/puzzles.yaml": "87de4a0ef9f432289ec8d280966a17557b574dbbb68dcead84e93f2f7882e22c",
    # Row 1440: the same puzzle on a host at rest, a new spec beside puzzles.yaml.
    "catalog/examples/pathway_puzzles/puzzles-rest.yaml": "ff4a3293f7f81f2f41ea45f1299d63f164c93d28d4e6c1e35c72ee649aa2e9db",
    # Bench world 1, pinned on acceptance (row 1433); re-pinned by row 1434 (molecule
    # order shuffled per seed, chain levels drawn and rates derived, the ask states the read clock),
    # and again when the world began on a state the integrator holds bit for bit (levels moved <= 32 ulps;
    # every key and score unchanged).
    "catalog/examples/regulator/regulator.yaml": "e88c01d11fdfc2bff1412ad1f1f9f096867832268422a3e73f641d3b6f4a513b",
    # Bench world 2, pinned after burn-worlds (per-seed pool order, _settle at rest) landed.
    "catalog/examples/relay/relay.yaml": "e473f8de4217fa588e8523262977e561138f18606ddba5c02a1ce38803160d8f",
    # Row 1455: the same network drawn to an exact shape, a new spec beside relay.yaml.
    "catalog/examples/relay/relay-shaped.yaml": "9688a3015554237c384f98cadbd89ba03119c01e18ab5c091bcb7e1f3a696ea3",
}


def test_the_scheme_is_d1():
    """The pins below are ``d1:`` digests; a scheme bump re-pins them."""
    assert DRAFT_FINGERPRINT_SCHEME == "d1"


@pytest.mark.parametrize("rel", sorted(PINS))
def test_draft_fingerprints_are_pinned(rel):
    problem, _worlds, drafts = draft_conditions(load_spec(REPO / rel))
    assert problem is None
    assert all(d.startswith("d1:") for by_index in drafts.values() for d in by_index.values())
    got = hashlib.sha256(json.dumps(drafts, sort_keys=True).encode()).hexdigest()
    assert got == PINS[rel], (
        f"{rel}: the draft fingerprints moved — every recorded run of this spec would refuse to "
        "resume. Undo the change, or bump DRAFT_FINGERPRINT_SCHEME and re-pin."
    )


# ── L4: no process-dependent leaf, no traceback ──────────────────────────


class _Obj:
    pass


@dataclasses.dataclass
class _Late:
    a: int
    b: int = dataclasses.field(init=False)


class _Colour(enum.Enum):
    RED = 1


def test_an_object_key_or_object_array_carries_no_address():
    one, two = _Obj(), _Obj()
    for value in ({one: 1}, {(one, "x"): 1}, np.array([one, 1], dtype=object)):
        text = _canonical_json(_stable_plain(value))
        assert "0x" not in text and " at " not in text
    # Two keys whose plain forms collide are both kept, ordered by value.
    assert _stable_plain({one: 2, two: 1}) == {
        '__key__{"__type__":"' + f"{__name__}._Obj" + '"}': 1,
        '__key__{"__type__":"' + f"{__name__}._Obj" + '"}#1': 2,
    }
    # str / int / float keys are what they were (the catalog pins prove it).
    assert _stable_plain({"a": 1, 2: 3, 1.5: 4}) == {"a": 1, "2": 3, "1.5": 4}


def test_an_unset_init_false_field_and_exact_types():
    assert _stable_plain(_Late(1)) == {"__type__": "_Late", "a": 1, "b": {"__unset__": True}}
    assert _stable_plain(_Colour.RED) == {"__enum__": f"{__name__}._Colour", "value": 1}
    assert _stable_plain(Fraction(1, 3)) == {"__type__": "Fraction", "value": "1/3"}
    assert _stable_plain(b"ab") == {"__type__": "bytes", "hex": "6162"}


def test_a_fingerprint_fault_is_a_preflight_verdict(monkeypatch):
    def boom(world, task):
        raise TypeError("unhashable leaf")

    monkeypatch.setattr(guards, "draft_fingerprint", boom)
    flight = preflight(load_spec(REPO / "catalog/experiments/exp04-zero.yaml"))
    assert not flight.ok
    assert "fingerprint error TypeError: unhashable leaf" in str(flight.refusal)
