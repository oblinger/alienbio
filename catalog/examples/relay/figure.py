"""Draw the relay network's intended regime at one seed: the hidden network,
what a survey of single pulls shows of it, and the controlled experiment
that separates a direct action from a passed-on one.

    python catalog/examples/relay/figure.py OUT.png [seed] [factors]

The source of ``doc/Design/ABIO Bench World 2 regime.png`` (seed 12, six
pools)."""

from __future__ import annotations

import math
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, Rectangle

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402
from alienbio.suite.dist import Seed  # noqa: E402
from alienbio.suite.runner import run  # noqa: E402
from alienbio.suite.verify import SimConfig  # noqa: E402

STEPS = 50
RAISES, LOWERS = "#2a7f3f", "#b3261e"


def _network(ax, d) -> None:
    pools = d["pools"]
    at = {p: (math.cos(a), math.sin(a)) for p, a in ((p, math.pi / 2 - 2 * math.pi * i / len(pools)) for i, p in enumerate(pools))}
    for (src, dst), edge in d["edges"].items():
        colour = RAISES if edge["effect"] == "raises" else LOWERS
        ax.add_patch(FancyArrowPatch(
            at[src], at[dst], arrowstyle="-|>" if edge["effect"] == "raises" else "-[", mutation_scale=14,
            color=colour, linewidth=1.6, shrinkA=13, shrinkB=13, connectionstyle="arc3,rad=0.12",
        ))
    for p, (x, y) in at.items():
        ax.text(x, y, p, ha="center", va="center", fontsize=9, bbox={"boxstyle": "circle", "fc": "white", "ec": "0.3"})
    ax.set_xlim(-1.4, 1.4)
    ax.set_ylim(-1.4, 1.4)
    ax.set_aspect("equal")
    ax.axis("off")
    ax.set_title("the hidden network\n(green arrow raises, red bar lowers)", fontsize=9)


def _survey(ax, d) -> None:
    pools = d["pools"]
    pulled = {p: helpers._steady(d, {p: helpers.PULL}) for p in pools}
    grid = [[100 * (pulled[a][b] - 1.0) if a != b else float("nan") for b in pools] for a in pools]
    image = ax.imshow(grid, cmap="RdBu", vmin=-100, vmax=100)
    for i, a in enumerate(pools):
        for j, b in enumerate(pools):
            if a != b and abs(grid[i][j]) > 100 * helpers.DETECT:
                ax.text(j, i, f"{grid[i][j]:+.0f}", ha="center", va="center", fontsize=7)
            if (a, b) in d["edges"]:
                ax.add_patch(Rectangle((j - 0.5, i - 0.5), 1, 1, fill=False, edgecolor="black", linewidth=2))
    ax.set_xticks(range(len(pools)), pools, fontsize=8)
    ax.set_yticks(range(len(pools)), pools, fontsize=8)
    ax.set_xlabel("pool read, % from rest")
    ax.set_ylabel(f"supply pulled x{helpers.PULL:g}")
    ax.set_title("what single pulls show\n(boxed: the direct actions — the answer)", fontsize=9)
    plt.colorbar(image, ax=ax, fraction=0.046)


def _experiment(ax, d, seed: int) -> None:
    """The intended solver's controlled experiment on one source: the one
    with a direct action its survey row does not show, when there is one;
    else the one whose row has the most passed-on responses."""
    structure = helpers._structure(d)
    masked = {a for a, _b in (*structure["masked"], *structure["reversed"])}
    reach = helpers._reach(d)
    passed_on = {p: len(reach[p] - {dst for (src, dst) in d["edges"] if src == p}) for p in d["pools"]}
    source = max(d["pools"], key=lambda p: (p in masked, passed_on[p], p))
    turn = SimConfig(dt=0.1, steps=STEPS, sample_every=STEPS)
    world, task = helpers._build(d), helpers._task(d, turn, None, 0)
    dials = {"max_turns": 100, "sim_steps": STEPS}
    record = run(world, task, helpers._HoldCommitAgent(Seed(seed)), dials, Seed(seed).child("run"))
    lever = d["rxn_feed"][source]
    pool_of = {d["rxn_feed"][p]: p for p in d["pools"]}
    acts = [(t, a.target, a.value) for t, a in enumerate(record.action_log) if a.kind == "intervene"]
    pulls = [t for t, target, value in acts if target == lever and value > d["feed"][source] * 1.5]
    start = pulls[1]
    end = next(t for t, target, value in acts if t > start and target == lever)
    assert record.readout_series is not None
    turns = range(start, end + 2)
    for p in d["pools"]:
        if p == source:
            continue
        series = [100 * (record.readout_series[p][t] / d["rest"][p] - 1.0) for t in turns]
        direct = (source, p) in d["edges"]
        ax.plot(list(turns), series, marker="o", markersize=3, linewidth=2 if direct else 1, label=f"{p}{' (direct target)' if direct else ''}")
    for t, target, value in acts:
        if start <= t <= end:
            what = "pull" if t == start else "restore" if value == d["feed"][pool_of[target]] else "hold"
            ax.axvline(t, color="0.75", linestyle=":", linewidth=1)
            ax.text(t, ax.get_ylim()[1], f"{what}\n{pool_of[target]}", fontsize=6, ha="left", va="top", rotation=90)
    ax.axhline(0, color="0.5", linewidth=0.8)
    ax.set_xlabel("turn (a reading is the level at the start of the turn)")
    ax.set_ylabel("% from rest")
    ax.set_title(f"the controlled experiment on {source}: hold each mover at rest\nby its own supply; what still moves is direct", fontsize=9)
    ax.legend(fontsize=7, loc="center left", bbox_to_anchor=(1.01, 0.5))


def main(out: str, seed: int = 12, factors: int = 6) -> None:
    d = helpers._draw(Seed(seed), factors)
    fig, axes = plt.subplots(1, 3, figsize=(17, 4.8), gridspec_kw={"width_ratios": [1, 1.15, 1.6]})
    _network(axes[0], d)
    _survey(axes[1], d)
    _experiment(axes[2], d, seed)
    fig.tight_layout()
    fig.savefig(out, dpi=110)


if __name__ == "__main__":
    main(sys.argv[1], *(int(a) for a in sys.argv[2:4]))
