"""The per-alert trace (docs/contracts.md section 5.4, plan §9.3)."""

from typing import Protocol

from aml_agent.contracts import TraceEntry


class TraceSink(Protocol):
    """Receives one entry per call. Entries hold case data, so they stay in the run folder."""

    def write(self, entry: TraceEntry) -> None:
        """Append one entry to its alert's trace."""
        ...
