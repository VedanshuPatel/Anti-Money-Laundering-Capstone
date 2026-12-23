"""The trace on disk: one JSONL file per alert (docs/contracts.md section 5.4)."""

from collections.abc import Iterator
from pathlib import Path
from urllib.parse import quote

from pydantic import ValidationError

from aml_agent.contracts import TraceEntry


class JsonlTraceSink:
    """Appends each entry to `<folder>/<alert ID>.jsonl`. Entries hold case data, so they stay in the run folder."""

    def __init__(self, folder: Path) -> None:
        self._folder = folder

    def write(self, entry: TraceEntry) -> None:
        self._folder.mkdir(parents=True, exist_ok=True)
        with self._path(entry.alert_id).open("ab") as file:
            file.write(entry.model_dump_json().encode() + b"\n")

    def entries(self, alert_id: str) -> tuple[TraceEntry, ...]:
        """The alert's entries in the order written. A line that a stopped run left half written is passed over."""
        path = self._path(alert_id)
        return tuple(_readable(path.read_bytes().split(b"\n"))) if path.exists() else ()

    def _path(self, alert_id: str) -> Path:
        # The ID comes from the service, so it is quoted and can never name a path outside the folder.
        return self._folder / f"{quote(alert_id, safe='')}.jsonl"


def _readable(lines: list[bytes]) -> Iterator[TraceEntry]:
    for line in lines:
        try:
            yield TraceEntry.model_validate_json(line)
        except ValidationError:
            continue
