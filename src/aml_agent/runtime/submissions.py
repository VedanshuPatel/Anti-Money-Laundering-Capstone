"""The `submissions.json` writer (plan §3.2 step 10, docs/OUTPUT_CONTRACT.md)."""

import json
import os
import tempfile
from collections.abc import Collection, Sequence
from pathlib import Path

from aml_agent.contracts import AmlAgentError, Draft


class SubmissionsIncomplete(AmlAgentError):  # noqa: N818
    """An alert the run has seen has no entry, so the file is not finished (ADR 0008)."""


def write_submissions(path: Path, drafts: Sequence[Draft]) -> None:
    """Write the whole file again from the posted drafts. A reader sees the old file or the new one, never half."""
    text = json.dumps([draft.model_dump(mode="json") for draft in drafts], indent=1, ensure_ascii=False)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as file:
        file.write(text + "\n")
        file.flush()
        os.fsync(file.fileno())
    os.replace(file.name, path)


def finish_submissions(path: Path, drafts: Sequence[Draft], seen: Collection[str]) -> None:
    """Write the file, then refuse to call it finished unless it has exactly one entry per alert seen."""
    write_submissions(path, drafts)
    entries = [draft.alert_id for draft in drafts]
    problems = {
        "no entry": sorted(set(seen) - set(entries)),
        "never seen": sorted(set(entries) - set(seen)),
        "more than one entry": sorted({alert_id for alert_id in entries if entries.count(alert_id) > 1}),
    }
    if any(problems.values()):
        found = "; ".join(f"{what}: {', '.join(ids)}" for what, ids in problems.items() if ids)
        raise SubmissionsIncomplete(f"{path.name} is not finished. {found}")
