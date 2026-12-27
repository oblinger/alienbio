"""Measure the relay network outside its spec: the three scripted agents
over many seeds per network size, with what each world asked of them.

    python catalog/examples/relay/sweep.py OUT.png [seeds] [sizes] [max_turns] [shape]

``shape`` fixes the network's shape at every size given, as
``depth=6,actions=18,acting=9,second_routes=2`` (all four), and adds
``thrift-commit``, the solver that skips the experiments the survey answers.
Prints one markdown table row per size and draws the scores and the
inference load against size. The source of the size table and of
``doc/Design/ABIO Bench World 2 gap.png`` (60 seeds; sizes 4,6,8,12,16; 160
turns, so no agent runs out)."""

from __future__ import annotations

import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Optional

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from alienbio.suite.dist import Seed
from alienbio.suite.experiment import AGENTS, DRAFTERS, load_spec
from alienbio.suite.runner import run

AGENT_NAMES = ("hold-commit", "reduce-commit", "response-commit")
#: A shaped sweep also runs the thriftier solver: its turns are not fixed by the shape.
SHAPED_AGENT_NAMES = (*AGENT_NAMES, "thrift-commit")
LOAD = ("actions", "indirect", "double", "reversed", "longest_route")


def _mean(values) -> float:
    values = list(values)
    return sum(values) / len(values)


def _edge_f1(record, key) -> float:
    answer = record.answer["value"] if record.answer and isinstance(record.answer["value"], dict) else {}
    hits = sum(1 for action, effect in answer.items() if key.get(action) == effect)
    return 2 * hits / (len(answer) + len(key))


def measure(seeds: int, sizes: list[int], max_turns: int, shape: Optional[Mapping[str, int]] = None) -> dict[int, dict]:
    names = SHAPED_AGENT_NAMES if shape else AGENT_NAMES
    spec = load_spec(Path(__file__).resolve().parent / "relay.yaml")
    out: dict[int, dict] = {}
    for n in sizes:
        dials = {"factors": n, "max_turns": max_turns, "sim_steps": 50, **(shape or {})}
        rows: dict[str, list] = {key: [] for key in (*LOAD, "redraws", "experiments", "keys")}
        runs: dict[str, dict[str, list]] = {a: {"score": [], "f1": [], "turns": []} for a in names}
        for s in range(seeds):
            world, task = DRAFTERS["relay"](Seed(s).child("draft"), dict(dials))
            oracle = task.setup["oracle"]["relay"]
            rows["actions"].append(len(oracle["key"]))
            rows["indirect"].append(oracle["indirect"])
            rows["double"].append(len(oracle["double"]))
            rows["reversed"].append(len(oracle["reversed"]) + len(oracle["masked"]))
            rows["longest_route"].append(oracle["longest_route"])
            rows["redraws"].append(oracle["redraws"])
            rows["keys"].append(tuple(sorted(oracle["key"].items())))
            for name in names:
                agent = AGENTS[name](spec)(Seed(s).child("agent"), dict(dials))
                record = run(world, task, agent, dict(dials), Seed(s).child("run"))
                assert not record.error, record.error
                runs[name]["score"].append(record.objective_score)
                runs[name]["f1"].append(_edge_f1(record, oracle["key"]))
                runs[name]["turns"].append(len(record.action_log))
                if name == "hold-commit":
                    rows["experiments"].append(agent.experiments)
        out[n] = {"rows": rows, "runs": runs}
        print(
            f"| {n} | {_mean(rows['actions']):.1f} | {_mean(rows['indirect']):.1f} | {_mean(rows['double']):.2f} | "
            f"{_mean(rows['reversed']):.2f} | {_mean(rows['longest_route']):.1f} / {max(rows['longest_route'])} | "
            + " | ".join(f"{_mean(runs[a]['score']):.3f} ({_mean(runs[a]['f1']):.2f})" for a in names)
            + f" | {_mean(runs['hold-commit']['turns']):.1f} / {max(runs['hold-commit']['turns'])} | "
            f"{_mean(rows['experiments']):.1f} | {sum(1 for r in rows['redraws'] if r)} | {len(set(rows['keys']))} |"
            + (f" {_mean(runs['thrift-commit']['turns']):.1f} |" if shape else ""),
            flush=True,
        )
    return out


def draw(out: str, data: dict[int, dict]) -> None:
    sizes = sorted(data)
    fig, (left, right) = plt.subplots(1, 2, figsize=(11, 3.8))
    for name, colour in zip(data[sizes[0]]["runs"], ("#1b6e3c", "#c77700", "#b3261e", "#1f5fa8")):
        left.plot(sizes, [_mean(data[n]["runs"][name]["score"]) for n in sizes], marker="o", color=colour, label=name)
    left.set_xlabel("factors (pools in the network)")
    left.set_ylabel("mean score (whole mechanism right)")
    left.set_ylim(-0.05, 1.05)
    left.set_xticks(sizes)
    left.grid(alpha=0.3)
    left.legend(fontsize=8)
    left.set_title("the foils stop at the survey of single pulls", fontsize=10)
    for field, label in (
        ("actions", "direct actions (the answer)"),
        ("indirect", "passed-on responses to explain away"),
        ("double", "direct actions with a second route"),
        ("reversed", "... that a single pull shows reversed or not at all"),
        ("longest_route", "longest route"),
    ):
        right.plot(sizes, [_mean(data[n]["rows"][field]) for n in sizes], marker="o", label=label)
    right.set_xlabel("factors (pools in the network)")
    right.set_ylabel("mean per world")
    right.set_xticks(sizes)
    right.grid(alpha=0.3)
    right.legend(fontsize=8)
    right.set_title("what a world asks of the agent", fontsize=10)
    fig.tight_layout()
    fig.savefig(out, dpi=110)


if __name__ == "__main__":
    seeds = int(sys.argv[2]) if len(sys.argv) > 2 else 60
    sizes = [int(v) for v in sys.argv[3].split(",")] if len(sys.argv) > 3 else [4, 6, 8, 12, 16]
    max_turns = int(sys.argv[4]) if len(sys.argv) > 4 else 160
    shape = {k: int(v) for k, v in (part.split("=") for part in sys.argv[5].split(","))} if len(sys.argv) > 5 else None
    draw(sys.argv[1], measure(seeds, sizes, max_turns, shape))
