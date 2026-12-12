"""The ``bio`` CLI commands.

Commands:
    suite        - run / resume / aggregate / report a declared experiment
    config       - show / set the framework configuration (keys, model)
    test-matrix  - the capability matrix: dimensions and the tests that prove them
    report       - run the suite and write what it tested, and whether it passed, as one page
    verify-relations - the metamorphic relations (M-Harden.3, H5)
"""

from __future__ import annotations

from .config_cmd import config_command
from .report_cmd import report_command
from .suite_cmd import suite_command
from .test_matrix_cmd import test_matrix_command
from .verify_relations_cmd import verify_relations_command

COMMANDS = {
    "config": config_command,
    "report": report_command,
    "suite": suite_command,
    "test-matrix": test_matrix_command,
    "verify-relations": verify_relations_command,
}

__all__ = ["COMMANDS", "config_command", "report_command", "suite_command", "test_matrix_command", "verify_relations_command"]
