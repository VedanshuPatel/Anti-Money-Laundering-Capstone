"""The trace on disk: one JSONL file per alert (docs/contracts.md section 5.4)."""

from pathlib import Path
from urllib.parse import quote

from aml_agent.contracts import TraceEntry


class JsonlTraceSink:
    """Appends each entry to `<folder>/<alert ID>.jsonl`. Entries hold case data, so they stay in the run folder."""

    def __init__(self, folder: Path) -> None:
        self._folder = folder

    def write(self, entry: TraceEntry) -> None:
        self._folder.mkdir(parents=True, exist_ok=True)
        # The ID comes from the service, so it is quoted and can never name a path outside the folder.
        path = self._folder / f"{quote(entry.alert_id, safe='')}.jsonl"
        with path.open("ab") as file:
            file.write(entry.model_dump_json().encode() + b"\n")
