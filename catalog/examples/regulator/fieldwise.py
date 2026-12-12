"""Print a regulator run's field-wise report: per agent, the fraction of
trials right on each key field (regulator, effect, substrate, product) beside
the all-or-nothing score.

    python catalog/examples/regulator/fieldwise.py [RUN_DIR]

RUN_DIR defaults to ``runs/examples/regulator`` (the zero's ``out_dir``)."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402
from alienbio.suite.store import read_records  # noqa: E402


def main(run_dir: str = "runs/examples/regulator") -> None:
    records = [record for _line, _parsed, record in read_records(Path(run_dir) / "records.jsonl")]
    table = helpers.fieldwise(records)
    print("| Agent | " + " | ".join(helpers.FIELDS) + " | all |")
    print("|---" * (len(helpers.FIELDS) + 2) + "|")
    for agent, row in table.items():
        print(f"| `{agent}` | " + " | ".join(f"{row[f]:.3f}" for f in (*helpers.FIELDS, "all")) + " |")


if __name__ == "__main__":
    main(*sys.argv[1:2])
