"""Draw the regulator world's intended regime: what the chain does when each
kind of supply is held at PULL times its rate, beside the untouched world.

    python catalog/examples/regulator/figure.py OUT.png [seed]

The source of ``doc/Design/ABIO Bench World 1 regime.png`` (seed 7, a
five-pool chain, four candidates)."""

from __future__ import annotations

import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402
from alienbio.suite.arch_diagnose import perturb_reaction_rate  # noqa: E402
from alienbio.suite.dist import Seed  # noqa: E402
from alienbio.suite.verify import SimConfig  # noqa: E402

SECONDS = 12


def main(out: str, seed: int = 7) -> None:
    d = helpers._draw(Seed(seed), 5, 4)
    world, rest, chain = helpers._build(d), helpers._resting_levels(d), d["chain"]
    sim = SimConfig(dt=0.1, steps=SECONDS * 10, sample_every=1)
    times = [i * 0.1 for i in range(SECONDS * 10 + 1)]
    sub, prod = chain[d["step"]], chain[d["step"] + 1]
    panels = [
        ("untouched (what idle sees)", None),
        (f"regulator {d['regulator']} supply x{helpers.PULL:g} ({d['effect']} {sub} -> {prod})", d["regulator"]),
        (f"tributary {d['tributary']} supply x{helpers.PULL:g} (joins at {chain[d['join']]})", d["tributary"]),
        (f"inert {d['inert'][0]} supply x{helpers.PULL:g}", d["inert"][0]),
    ]
    fig, axes = plt.subplots(1, 4, figsize=(17, 3.8), sharey=True)
    for ax, (title, candidate) in zip(axes, panels):
        w = world if candidate is None else perturb_reaction_rate(world, d["rxn_feed"][candidate], helpers.PULL)
        levels = helpers._levels(w, sim)
        for i, pool in enumerate(chain):
            role = " (substrate)" if pool == sub else " (product)" if pool == prod else ""
            ax.plot(times[: len(levels)], [100 * (s[pool] - rest[pool]) / rest[pool] for s in levels], label=f"chain {i + 1}: {pool}{role}")
        ax.axvline(1.0, color="0.6", linestyle=":", linewidth=1)
        ax.set_title(title, fontsize=9)
        ax.set_xlabel("seconds (dotted: one turn)")
        ax.grid(alpha=0.3)
    axes[0].set_ylabel("chain pool, % change from rest")
    axes[0].legend(fontsize=7, loc="upper left")
    fig.tight_layout()
    fig.savefig(out, dpi=110)


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 7)
