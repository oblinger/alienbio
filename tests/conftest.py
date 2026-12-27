"""Test-wide safety net: no test reaches a live model provider (T091 Q, plausible 3).

Every test runs with every provider's key variables (``_KEY_VARS``) removed
from the environment, and with each real SDK's client classes
``__init__`` (``anthropic.Anthropic``, ``anthropic.AsyncAnthropic`` — so every
alias, ``anthropic.Client`` / ``AsyncClient`` included, and every module-scope
``from anthropic import Anthropic``; ``openai.OpenAI`` / ``AsyncOpenAI``;
``google.genai.Client``) replaced by a function
raising ``RuntimeError("live provider in tests")`` — so the real provider
factory, ``suite.llm_agent.default_anthropic_llm_fn``, raises before any
request even when a key would otherwise resolve (a dev shell that exports it
from the Keychain, a key in the alienbio config file). A test that stubs the
SDK (``monkeypatch.setitem(sys.modules, "anthropic", …)``) is unaffected: it
never touches the real module.

A test that must reach the real provider opts in with ``@pytest.mark.live``;
such a test keeps the environment and the real SDK, and is SKIPPED unless
``ABIO_LLM_E2E=1`` is set — so a bare ``pytest`` never spends.
"""

from __future__ import annotations

import importlib
import os

import pytest

_KEY_VARS = (
    "ANTHROPIC_API_KEY", "ALIENBIO_ANTHROPIC_API_KEY",
    "OPENAI_API_KEY", "ALIENBIO_OPENAI_API_KEY",
    "GOOGLE_API_KEY", "GEMINI_API_KEY", "ALIENBIO_GOOGLE_API_KEY",
)

#: Each SDK's module and the client classes whose ``__init__`` is replaced.
_SDK_CLIENTS = (
    ("anthropic", ("Anthropic", "AsyncAnthropic")),
    ("openai", ("OpenAI", "AsyncOpenAI")),
    ("google.genai", ("Client",)),
)


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers", "live: reaches a real model provider (spends money); skipped unless ABIO_LLM_E2E=1"
    )


def pytest_report_header(config: pytest.Config) -> str:
    from tests.cpu import cpu_scale

    return f"cpu budget scale: {cpu_scale():.2f}x the dev Mac (tests/cpu.py)"


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if os.environ.get("ABIO_LLM_E2E"):
        return
    skip = pytest.mark.skip(reason="live provider test: set ABIO_LLM_E2E=1 (and a key) to run")
    for item in items:
        if item.get_closest_marker("live") is not None:
            item.add_marker(skip)


def _refuse_live_provider(*args: object, **kwargs: object) -> object:
    raise RuntimeError("live provider in tests")


@pytest.fixture(autouse=True)
def _no_live_provider(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    if request.node.get_closest_marker("live") is not None:
        return
    for var in _KEY_VARS:
        monkeypatch.delenv(var, raising=False)
    for module, names in _SDK_CLIENTS:
        try:
            sdk = importlib.import_module(module)
        except ImportError:
            continue  # no SDK, no live path
        # The classes' own ``__init__``, not the module names: every alias
        # (``anthropic.Client`` / ``AsyncClient``) and every ``from anthropic
        # import Anthropic`` taken at module scope reach the same class (T091 X8).
        for name in names:
            cls = getattr(sdk, name, None)
            if isinstance(cls, type):
                monkeypatch.setattr(cls, "__init__", _refuse_live_provider)
