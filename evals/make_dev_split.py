"""Split the dev alerts into a build half and a checkpoint half by reason code. Run once, then commit the file."""

import json
from collections import defaultdict
from collections.abc import Mapping
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
LABELS = ROOT / "feedback" / "dev_labels.json"
OUTPUT = ROOT / "evals" / "dev_split.json"


def split_alerts(labels: Mapping[str, Mapping[str, Any]]) -> dict[str, list[str]]:
    """Group alerts by their reason codes, then deal each group out in turn, build half first."""
    groups: dict[tuple[str, ...], list[str]] = defaultdict(list)
    for alert_id in sorted(labels):
        groups[tuple(sorted(labels[alert_id]["reasons"]))].append(alert_id)

    halves: dict[str, list[str]] = {"build": [], "checkpoint": []}
    for reasons in sorted(groups):
        for position, alert_id in enumerate(groups[reasons]):
            halves["build" if position % 2 == 0 else "checkpoint"].append(alert_id)
    return {name: sorted(alert_ids) for name, alert_ids in halves.items()}


def main() -> None:
    if OUTPUT.exists():
        raise SystemExit(f"{OUTPUT.name} already exists. It is made once and never regenerated.")
    split = split_alerts(json.loads(LABELS.read_text(encoding="utf-8")))
    OUTPUT.write_text(json.dumps(split, indent=2) + "\n", encoding="utf-8")
    print(f"build: {len(split['build'])}, checkpoint: {len(split['checkpoint'])}")


if __name__ == "__main__":
    main()
