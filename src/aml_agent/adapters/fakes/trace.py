"""A trace held in memory, one list of entries per alert."""

from aml_agent.contracts import TraceEntry


class MemoryTraceSink:
    def __init__(self) -> None:
        self._entries: dict[str, list[TraceEntry]] = {}

    def write(self, entry: TraceEntry) -> None:
        self._entries.setdefault(entry.alert_id, []).append(entry)

    def entries(self, alert_id: str) -> tuple[TraceEntry, ...]:
        """The alert's entries in the order written."""
        return tuple(self._entries.get(alert_id, ()))
