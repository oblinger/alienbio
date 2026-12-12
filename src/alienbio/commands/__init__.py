"""The ``bio`` CLI commands.

Commands:
    brief-check  - does every told brief state what its probe asks (M-Harden H2)
    conformance  - structural conformance with a model on the other end (M-Harden H7)
    suite        - run / resume / aggregate / report a declared experiment
    config       - show / set the framework configuration (keys, model)
    record       - capture a live run's raw provider calls into a cassette (M-Harden H4)
    replay       - re-run a cassette against its recorded replies, no network (M-Harden H4)
    test-matrix  - the capability matrix: dimensions and the tests that prove them
    report       - run the suite and write what it tested, and whether it passed, as one page
    verify       - check a drafter's world contract against its simulated dynamics
    verify-relations - the metamorphic relations (M-Harden.3, H5)
"""

from __future__ import annotations

from .brief_check_cmd import brief_check_command
from .conformance_cmd import conformance_command
from .config_cmd import config_command
from .record_cmd import record_command
from .replay_cmd import replay_command
from .report_cmd import report_command
from .suite_cmd import suite_command
from .test_matrix_cmd import test_matrix_command
from .verify_cmd import verify_command
from .verify_relations_cmd import verify_relations_command

COMMANDS = {
    "brief-check": brief_check_command,
    "config": config_command,
    "conformance": conformance_command,
    "record": record_command,
    "replay": replay_command,
    "report": report_command,
    "suite": suite_command,
    "test-matrix": test_matrix_command,
    "verify": verify_command,
    "verify-relations": verify_relations_command,
}

__all__ = ["COMMANDS", "brief_check_command", "config_command", "conformance_command", "record_command", "replay_command", "report_command", "suite_command", "test_matrix_command", "verify_command", "verify_relations_command"]
