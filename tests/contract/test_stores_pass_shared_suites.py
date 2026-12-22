"""The journal and the trace on disk pass the shared suites (docs/contracts.md section 7)."""

import pytest

from aml_agent.adapters.fakes import FakeClock
from aml_agent.adapters.store.jsonl_trace import JsonlTraceSink
from aml_agent.adapters.store.sqlite_journal import open_journal
from aml_agent.contracts import TraceEntry
from tests.contract.suites.journal import JournalSuite
from tests.contract.suites.trace import TraceSinkSuite


@pytest.mark.slow
class TestSqliteJournal(JournalSuite):
    @pytest.fixture
    async def journal(self, tmp_path):
        async with open_journal(tmp_path / "journal.sqlite", clock=FakeClock()) as journal:
            yield journal


@pytest.mark.slow
class TestJsonlTraceSink(TraceSinkSuite):
    @pytest.fixture
    def sink(self, tmp_path):
        return JsonlTraceSink(tmp_path)

    @pytest.fixture
    def read_back(self, tmp_path):
        def read(alert_id):
            path = tmp_path / f"{alert_id}.jsonl"
            lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
            return [TraceEntry.model_validate_json(line) for line in lines]

        return read
