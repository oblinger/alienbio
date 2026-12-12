"""M-Harden.6 (H4) — every committed cassette under ``tests/cassettes/``
replays on every commit: real model text through today's pipeline, no
network, no key. Skips cleanly while the folder holds none.

Capturing one is a live, paid run (see :mod:`alienbio.suite.cassette`)::

    bio record --cassette tests/cassettes/<name>.json <unguarded spec.yaml>
"""

from __future__ import annotations

import sys
import types

import pytest

from alienbio.suite.cassette import cassette_violation, read_cassette, replay_cassette, standing_cassettes, cassette_spec

CASSETTES = standing_cassettes()


@pytest.mark.parametrize("path", CASSETTES or [None], ids=[p.stem for p in CASSETTES] or ["none"])
def test_a_standing_cassette_replays_with_no_network(path, monkeypatch, tmp_path):
    if path is None:
        pytest.skip("no committed cassettes under tests/cassettes/ yet")

    class _Refuse:
        def __init__(self, *a, **k):
            raise AssertionError("a cassette replay reached the provider")

    monkeypatch.setitem(sys.modules, "anthropic", types.SimpleNamespace(Anthropic=_Refuse))
    doc = read_cassette(path)
    # Row 1059 Q1 = (A), held at the folder too: nothing guarded is committed.
    assert cassette_violation(cassette_spec(doc, path)) is None
    result = replay_cassette(path, out_dir=str(tmp_path / "run"))
    assert result.ok, "\n".join(result.problems)
