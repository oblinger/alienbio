"""TEMPORARY (row 1427): dump the golden zeros' records + az2 parts for a cross-platform diff."""
import platform
import sys
from pathlib import Path

import numpy

from alienbio.expr import Env
from alienbio.suite.experiment import load_spec, run_experiment

out_root = Path(sys.argv[1])
out_root.mkdir(parents=True, exist_ok=True)
REPO = Path(__file__).resolve().parent
for name in ["exp01", "exp04-zero", "exp06", "exp09", "exp10", "exp11", "exp02"]:
    run_experiment(load_spec(REPO / "catalog/experiments" / f"{name}.yaml"), out_dir=str(out_root / name))
path = REPO / "catalog/examples/pathway_puzzles/puzzles.yaml"
with open(out_root / "az2.txt", "w") as f:
    for seed in range(50):
        out = Env.standard(seed=seed, trusted=True).load(str(path)).force_all()
        host, chem = out["host"], out["host"].chemistry
        reactions = sorted(
            (name, sorted((m.name, s) for m, s in r.reactants.items()),
             sorted((m.name, s) for m, s in r.products.items()), r.rate)
            for name, r in chem.reactions.items()
        )
        parts = [seed, sorted(chem.molecules), reactions,
                 [(c.id, sorted(c.concentrations.items())) for c in host.compartments],
                 repr(out["puzzle"]["question"]), repr(out["puzzle"]["objective"]), repr(out["full_credit"])]
        f.write(repr(parts) + "\n")
(out_root / "platform.txt").write_text(f"{platform.platform()} numpy {numpy.__version__}\n")
