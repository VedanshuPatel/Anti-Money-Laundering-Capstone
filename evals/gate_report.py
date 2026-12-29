"""Score a finished run and write its gate table, its error analysis by reason code and the value-case inputs.

    uv run python -m evals.gate_report runs/<run name> --data <folder> --labels <file>

On the dev set, `--half build` or `--half checkpoint` scores one half. The blind set is scored whole.

The kit's unmodified checker does the scoring. The report names no alert, so it can be shared for the blind set
(docs/test-strategy.md section 6). The checker's own report, which does name them, stays in the output folder.
The exit code is the checker's: 0 when every gate passes, 1 when one fails and 2 for an input error.
"""

import argparse
import json
import sys
from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from evals.build_half import ROOT, check_submissions

SPLIT = ROOT / "evals" / "dev_split.json"
ALERTS_A_MONTH = 2300
FALSE_ALARMS = 0.93
"""The client's baseline (BRIEF section 1)."""


def labels_for(labels: Mapping[str, Any], half: str | None) -> dict[str, Any]:
    if half is None:
        return dict(labels)
    wanted = set(json.loads(SPLIT.read_text(encoding="utf-8"))[half])
    return {alert_id: label for alert_id, label in labels.items() if alert_id in wanted}


def submissions_for(path: Path, labels: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    """The entries of the labelled alerts, or all of them. The checker refuses an alert it has no label for, so only
    a run that is scored in halves is filtered. Otherwise an unexpected alert must show."""
    entries: list[dict[str, Any]] = json.loads(path.read_text(encoding="utf-8"))
    return entries if labels is None else [entry for entry in entries if entry["alert_id"] in labels]


def write_report(report: Mapping[str, Any]) -> str:
    """The report as Markdown."""
    metrics = report["metrics"]
    lines = ["# Gate report", "", f"{report['submitted']} of {report['alerts']} alerts have a draft.", ""]
    lines += ["| Gate | Threshold | Result | |", "| --- | --- | --- | --- |"]
    lines += [
        f"| {name} | {gate['threshold']} | {gate['value']} | {'PASS' if gate['passed'] else 'FAIL'} |"
        for name, gate in report["gates"].items()
    ]
    lines += ["", "## Errors by reason code", ""]
    lines += [
        "| Reason | Right | Wrongly given | Missed | Precision | Recall |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    lines += [
        f"| {code} | {row['tp']} | {row['fp']} | {row['fn']} | {_shown(row['precision'])} | {_shown(row['recall'])} |"
        for code, row in report["per_reason"].items()
    ]
    failed = Counter(name for alert in report["per_alert"] for name, passed in alert["checks"].items() if not passed)
    lines += ["", "## Errors by field", "", "| Check | Alerts that fail it |", "| --- | --- |"]
    lines += [f"| {name} | {count} |" for name, count in failed.most_common()] or ["| None | 0 |"]
    closed = round(ALERTS_A_MONTH * FALSE_ALARMS * metrics["false_alarm_closure_rate"])
    lines += ["", "## Inputs for the value case", "", "| Quantity | Measured |", "| --- | --- |"]
    lines += [
        f"| Alerts a month drafted as a correct closure, at the bank's 93% mix | {closed:,} of {ALERTS_A_MONTH:,} |",
        f"| Escalations caught | {metrics['escalation_recall']:.0%} |",
        f"| Citations that are valid | {metrics['citation_validity']:.0%} |",
        "| Review time per drafted alert | Not measured here: time people on the drafts |",
        "",
        "Analysts still review every draft, so what is saved is review time, not alerts.",
    ]
    return "\n".join(lines) + "\n"


def _shown(value: float | None) -> str:
    return "none given" if value is None else str(value)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m evals.gate_report", description="Score a finished run folder.")
    parser.add_argument("run_folder", type=Path, help="runs/<run name>")
    parser.add_argument("--data", type=Path, required=True, help="the folder with dataset.json")
    parser.add_argument("--labels", type=Path, required=True)
    parser.add_argument("--half", choices=("build", "checkpoint"), help="score one half of the dev set")
    args = parser.parse_args(argv)
    try:
        labels = labels_for(json.loads(args.labels.read_text(encoding="utf-8")), args.half)
        entries = submissions_for(args.run_folder / "submissions.json", labels if args.half else None)
    except (OSError, ValueError) as error:
        print(f"Nothing was scored: {error}", file=sys.stderr)
        return 2
    # Beside the run folder, so labels are never among a run's own files.
    folder = args.run_folder.resolve().parent / f"{args.run_folder.resolve().name}-gates-{args.half or 'all'}"
    folder.mkdir(exist_ok=True)
    (folder / "submissions.json").write_text(json.dumps(entries), encoding="utf-8")
    (folder / "report.json").unlink(missing_ok=True)  # An earlier score must never be shown as this one.
    code = check_submissions(folder, args.data.resolve(), labels, quiet=True)
    if not (folder / "report.json").is_file():
        print("Nothing was scored: the checker stopped before its report", file=sys.stderr)
        return 2
    report = json.loads((folder / "report.json").read_text(encoding="utf-8"))
    if "metrics" not in report:
        print(f"Nothing was scored: {report['format_errors']}", file=sys.stderr)
        return code
    text = write_report(report)
    (folder / "gate-report.md").write_text(text, encoding="utf-8")
    print(text)
    return code


if __name__ == "__main__":
    sys.exit(main())
