"""The dev split (test strategy section 6): deterministic, and every repeated reason code is in both halves."""

import json
from collections import Counter
from pathlib import Path

from evals.make_dev_split import split_alerts

ROOT = Path(__file__).resolve().parents[3]
LABELS = json.loads((ROOT / "feedback" / "dev_labels.json").read_text(encoding="utf-8"))


def _codes(alert_ids):
    return {code for alert_id in alert_ids for code in LABELS[alert_id]["reasons"]}


def test_split_run_twice_gives_the_same_halves():
    reordered = dict(reversed(LABELS.items()))

    assert split_alerts(LABELS) == split_alerts(reordered)


def test_split_puts_every_alert_in_exactly_one_half():
    split = split_alerts(LABELS)

    assert sorted(split["build"] + split["checkpoint"]) == sorted(LABELS)


def test_split_puts_every_repeated_code_in_both_halves():
    counts = Counter(code for label in LABELS.values() for code in label["reasons"])
    repeated = {code for code, count in counts.items() if count >= 2}

    split = split_alerts(LABELS)

    assert repeated <= _codes(split["build"]) & _codes(split["checkpoint"])


def test_committed_split_matches_the_script():
    committed = json.loads((ROOT / "evals" / "dev_split.json").read_text(encoding="utf-8"))

    assert committed == split_alerts(LABELS)
