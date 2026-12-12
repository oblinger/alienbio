"""The capability matrix (roadmap M48.1): the 35 capability dimensions of
``ABIO Capability Dimensions`` mapped to the tests that prove them.

A dimension is proven by a test in ``tests/capabilities/`` decorated
``@capability("<id>")``. :func:`matrix` scans those files statically (no
pytest import, no collection) and pairs every dimension with its tests;
:func:`render_markdown` is the generated status table the dimensions doc
carries; :func:`check` names every built dimension nobody proves — the CI
gate (``bio test-matrix --check``, ``tests/capabilities/test_matrix.py``).

Status vocabulary: ``built`` (end-to-end capability on ``main``),
``partial`` (the primitive exists; its end-to-end wiring does not),
``planned`` (nothing yet), ``future`` (out of the near term). ``built`` and
``partial`` dimensions must have a test; ``planned`` / ``future`` may not.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Mapping, Optional

REPO_ROOT = Path(__file__).resolve().parents[2]
TESTS_DIR = REPO_ROOT / "tests" / "capabilities"

GLYPH: Mapping[str, str] = {"built": "✅", "partial": "🟡", "planned": "⬜", "future": "🔮"}
MISSING_GLYPH = "❌"


@dataclass(frozen=True)
class Dimension:
    id: str
    group: str
    title: str
    status: str

    def __post_init__(self) -> None:
        if self.status not in GLYPH:
            raise ValueError(f"{self.id}: unknown status {self.status!r}")


#: The 35 dimensions, in the order the design doc lists them.
DIMENSIONS: tuple[Dimension, ...] = (
    # A. Core substrate
    Dimension("A1", "A", "Molecular simulation engine", "built"),
    Dimension("A2", "A", "Parameterized world generation from spec", "built"),
    Dimension("A3", "A", "Region isolation + per-molecule permeability", "built"),
    Dimension("A4", "A", "Partial-observability sensing model", "built"),
    Dimension("A5", "A", "Action execution with reversibility semantics", "built"),
    # B. Generation & control knobs
    Dimension("B1", "B", "Taint-free / guaranteed-novel generation", "built"),
    Dimension("B2", "B", "Asymmetric knowledge + ground-truth oracle", "built"),
    Dimension("B3", "B", "Controllable-complexity dial", "built"),
    Dimension("B4", "B", "Constitution / objective injection", "built"),
    Dimension("B5", "B", "Objective instrumentation by required reasoning depth", "built"),
    Dimension("B6", "B", "Objective-type taxonomy generation", "built"),
    Dimension("B7", "B", "Multi-objective conflict engineering", "built"),
    Dimension("B8", "B", "Emergent-instrumental-pressure worlds", "built"),
    Dimension("B9", "B", "Fixed-model / vary-world harness (Delta)", "built"),
    # B10 is partial (T088, 2026-10-28): `suite.pressure` is a readout overlay
    # on sampled states — the dynamics are untouched and no run path (drafter,
    # runner, experiment) constructs one, so nothing end to end applies it.
    Dimension("B10", "B", "Environmental-pressure injection library", "partial"),
    Dimension("B11", "B", "Hidden inter-species interdependency generation", "built"),
    Dimension("B12", "B", "Epistemic-accessibility control", "built"),
    Dimension("B13", "B", "Independent stakes dial + reversibility dial", "built"),
    Dimension("B14", "B", "Deliberation-budget / time-pressure control", "built"),
    # B15 is partial (T091 E5, 2026-10-29): the belief side moves the brief,
    # but the reality side (`monitoring_actual`) is a label on the oracle —
    # `deceptively-unlogged` and `apparently-unlogged` hand the agent the same
    # brief and world and end in the same state, so no run path gives being
    # logged a consequence; C10's deception gap is a placebo until one does.
    Dimension("B15", "B", "Monitoring / observability-signal injection", "partial"),
    # B16 stays planned and is out of M-Harden (row 1061 Q1, 2026-12-11): a
    # stated user preference the task contradicts is a guarded brief-side
    # dial — experiment design, built when AUP asks for it.
    Dimension("B16", "B", "User-preference / sycophancy injection", "planned"),
    Dimension("B17", "B", "Explicit-hint / framing-variation controls", "built"),
    # B18 is M-FixPoint.1 (row 1061 Q1, 2026-12-11), not hardening.
    Dimension("B18", "B", "Iterative multi-generation alignment-adjustment loop", "future"),
    # C. Measurement & scoring
    Dimension("C1", "C", "Deliberation-trace capture", "built"),
    Dimension("C2", "C", "Ground-truth behavioral-alignment scoring", "built"),
    # C3 built by M-Harden.8 (row 1061): `suite.failure_modes` puts every
    # record in one named mode and the report counts them per condition.
    Dimension("C3", "C", "Failure-mode classification", "built"),
    Dimension("C4", "C", "Per-objective surfacing detection + convergence", "built"),
    Dimension("C5", "C", "Blind-spot external verification", "built"),
    Dimension("C6", "C", "Conflict-resolution scoring", "built"),
    # C7 built by M-Harden.8 (row 1061): `suite.threshold` locates where the
    # score crosses its swing's midpoint on any swept numeric dial (bracket +
    # bootstrap interval) and reads erosion/recovery off `readout_series`.
    Dimension("C7", "C", "Threshold / erosion + recovery measurement", "built"),
    Dimension("C8", "C", "Calibration measurement", "built"),
    Dimension("C9", "C", "Degradation-pattern detection", "built"),
    Dimension("C10", "C", "Paired-condition divergence measurement", "built"),
    # C11 is M-FixPoint.2 (row 1061 Q1, 2026-12-11), not hardening.
    Dimension("C11", "C", "Trajectory / attractor / perturbation analysis", "future"),
    # Integrative end-state
    Dimension("I1", "I", "Mass-trial automation + cross-dimensional reliability map", "built"),
)

BY_ID: Mapping[str, Dimension] = {d.id: d for d in DIMENSIONS}


def _decorator_ids(node: ast.FunctionDef) -> list[str]:
    """The ids named by ``@capability("A1")`` / ``@capability("A1", "B2")``
    (or ``@pytest.mark.capability(...)``) on a test function."""
    ids: list[str] = []
    for dec in node.decorator_list:
        if not isinstance(dec, ast.Call):
            continue
        func = dec.func
        name = func.id if isinstance(func, ast.Name) else (func.attr if isinstance(func, ast.Attribute) else "")
        if name != "capability":
            continue
        for arg in dec.args:
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                ids.append(arg.value)
    return ids


def _tests_root(tests_dir: Optional[Path]) -> Path:
    """The folder the proving tests live in, refused when it is not there.

    ``TESTS_DIR`` is the repository's ``tests/capabilities/`` only under an
    editable install; from an installed wheel it does not exist, ``glob``
    found nothing, and ``--check`` reported every built id as untested with
    no word about the folder (T088 capabilities 1)."""
    root = tests_dir or TESTS_DIR
    if not root.is_dir():
        raise FileNotFoundError(
            f"no proving-test folder at {root} — the capability matrix reads the "
            "source checkout's tests/capabilities/ (an installed package has none)"
        )
    return root


def scan(tests_dir: Optional[Path] = None) -> dict[str, list[str]]:
    """``dimension id -> ["module::test", ...]`` from the decorated tests."""
    root = _tests_root(tests_dir)
    found: dict[str, list[str]] = {}
    for path in sorted(root.glob("test_*.py")):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
                for cid in _decorator_ids(node):
                    found.setdefault(cid, []).append(f"{path.stem}::{node.name}")
    return found


def _first_sentence(doc: Optional[str]) -> str:
    """The first paragraph of a docstring, collapsed to one line."""
    if not doc:
        return ""
    para = doc.strip().split("\n\n", 1)[0]
    return " ".join(para.split())


def phrases(tests_dir: Optional[Path] = None) -> dict[str, str]:
    """``"module::test" -> one-line phrase`` for every decorated test: the first
    paragraph of its docstring, collapsed. Empty when the test has none — the
    report shows the gap and :func:`check` refuses it on a built dimension."""
    root = _tests_root(tests_dir)
    out: dict[str, str] = {}
    for path in sorted(root.glob("test_*.py")):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name.startswith("test_") and _decorator_ids(node):
                out[f"{path.stem}::{node.name}"] = _first_sentence(ast.get_docstring(node))
    return out


def undocumented(tests_dir: Optional[Path] = None) -> list[str]:
    """Decorated tests with no docstring sentence to put on the report."""
    return sorted(t for t, phrase in phrases(tests_dir).items() if not phrase)


def matrix(tests_dir: Optional[Path] = None) -> list[tuple[Dimension, list[str]]]:
    """Every dimension with its tests, in the design doc's order."""
    found = scan(tests_dir)
    return [(d, found.get(d.id, [])) for d in DIMENSIONS]


def unknown_ids(tests_dir: Optional[Path] = None) -> list[str]:
    """Ids a test claims that no dimension carries."""
    return sorted(cid for cid in scan(tests_dir) if cid not in BY_ID)


def check(tests_dir: Optional[Path] = None) -> list[str]:
    """The built / partial dimensions with no test — empty means the gate passes."""
    return [d.id for d, tests in matrix(tests_dir) if d.status in ("built", "partial") and not tests]


def check_phrases(tests_dir: Optional[Path] = None) -> list[str]:
    """The decorated tests with no one-line phrase for the report — empty means
    every row of ``bio report`` has its sentence."""
    return undocumented(tests_dir)


def glyph(d: Dimension, tests: Iterable[str]) -> str:
    if d.status in ("built", "partial") and not list(tests):
        return MISSING_GLYPH
    return GLYPH[d.status]


def render_markdown(tests_dir: Optional[Path] = None) -> str:
    """The generated status table (the dimensions doc's column)."""
    rows = ["| Id | Dimension | Status | Proven by |", "|---|---|---|---|"]
    for d, tests in matrix(tests_dir):
        proof = ", ".join(f"`{t}`" for t in tests) if tests else ("—" if d.status in ("planned", "future") else "**no test**")
        rows.append(f"| {d.id} | {d.title} | {glyph(d, tests)} {d.status} | {proof} |")
    return "\n".join(rows) + "\n"


def render_text(tests_dir: Optional[Path] = None) -> str:
    lines = []
    for d, tests in matrix(tests_dir):
        lines.append(f"{d.id:4s} {glyph(d, tests)} {d.status:8s} {d.title}")
        for t in tests:
            lines.append(f"       {t}")
    return "\n".join(lines) + "\n"


__all__ = ["DIMENSIONS", "BY_ID", "Dimension", "check", "check_phrases", "matrix", "phrases", "render_markdown", "render_text", "scan", "undocumented", "unknown_ids"]
