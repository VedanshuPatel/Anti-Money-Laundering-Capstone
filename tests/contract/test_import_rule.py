"""The import rule (docs/architecture.md section 2): a package never imports from a higher layer."""

from pathlib import Path

import pytest
from repo_checks.import_rule import check_source, check_tree

SRC = Path(__file__).resolve().parents[2] / "src"


@pytest.mark.parametrize(
    ("module", "source"),
    [
        pytest.param("aml_agent.contracts.flow", "import aml_agent.ports", id="contracts-imports-ports"),
        pytest.param("aml_agent.policy.engine", "from aml_agent.graph import queries", id="policy-imports-graph"),
        pytest.param("aml_agent.agents.flow", "from aml_agent.pipeline import steps", id="agents-import-pipeline"),
        pytest.param("aml_agent.runtime.poller", "from aml_agent import adapters", id="runtime-imports-adapters"),
        pytest.param("aml_agent.adapters.bank.http", "import aml_agent.graph", id="adapters-import-graph"),
        pytest.param("aml_agent.agents.flow", "from ..pipeline import steps", id="relative-import"),
        pytest.param("aml_agent.agents.flow", "def f():\n    import aml_agent.app", id="import-inside-function"),
        pytest.param("aml_agent.newpackage.x", "import aml_agent.contracts", id="package-not-in-the-table"),
    ],
)
def test_check_source_import_against_layer_order_is_reported(module, source):
    problems = check_source(source, module)

    assert len(problems) == 1


@pytest.mark.parametrize(
    ("module", "source"),
    [
        pytest.param("aml_agent.agents.flow", "import httpx", id="httpx-in-agents"),
        pytest.param("aml_agent.runtime.poller", "import sqlite3", id="sqlite3-in-runtime"),
        pytest.param("aml_agent.agents.documents", "from anthropic import AsyncAnthropic", id="model-sdk-in-agents"),
        pytest.param("aml_agent.agents.flow", "import networkx as nx", id="networkx-in-agents"),
    ],
)
def test_check_source_library_outside_its_package_is_reported(module, source):
    problems = check_source(source, module)

    assert len(problems) == 1


@pytest.mark.parametrize(
    ("module", "source"),
    [
        pytest.param("aml_agent.agents.flow", "from aml_agent.graph import queries", id="agents-import-graph"),
        pytest.param("aml_agent.agents.flow", "from aml_agent.agents import shared", id="same-package"),
        pytest.param("aml_agent.adapters.bank.http", "import httpx", id="httpx-in-adapters"),
        pytest.param("aml_agent.graph.case", "import networkx", id="networkx-in-graph"),
        pytest.param("aml_agent.app", "from aml_agent.adapters import fakes", id="app-imports-adapters"),
        pytest.param("aml_agent.policy.engine", "from decimal import Decimal", id="standard-library"),
    ],
)
def test_check_source_allowed_import_is_not_reported(module, source):
    problems = check_source(source, module)

    assert problems == []


def test_check_tree_repository_source_has_no_breach():
    problems = check_tree(SRC)

    assert problems == []
