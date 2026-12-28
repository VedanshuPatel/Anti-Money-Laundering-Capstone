"""Compare policy coverage in two local banks using only input records and reference labels."""

import json
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

HOME = Path(__file__).resolve().parent
ROOT = HOME.parents[1]
CUTOFF = "2026-07-01"
ROWS = {
    "alerts": "All alerts",
    "new": "POL-ALERT-2026 reviews",
    "rm12": "RM-12 alerts",
    "max_incoming": "Most credits in a single 2026-edition lookback",
    "raw_window": "At least 8 credits in a 10-day span",
    "payer_window": "At least 8 personal credits from 6 distinct people in that span",
    "funnel": "Expected funnel_activity reason",
    "june_last": "Review on June 30, 2026",
    "july_first": "Review on July 1, 2026",
    "crossover": "Debit before July 1, review on or after July 1",
    "new_round_trip": "Expected round_tripping under the 2026 edition",
    "multi": "At least two simultaneous reasons",
    "reasons": "Distinct reason codes represented",
}


def windows(bank, alert):
    end = date.fromisoformat(alert["alert_date"])
    credits = []
    for tx in bank["transactions"]:
        if tx["to_account"] != alert["account_id"]:
            continue
        day = date.fromisoformat(tx["date"])
        if end - timedelta(days=30) <= day <= end:
            sender = bank["accounts"][tx["from_account"]]["holder_id"]
            personal = bank["entities"].get(sender, {}).get("type") == "person"
            credits.append((day, sender if personal else None))
    enough, people = False, False
    for start in {day for day, _ in credits}:
        payers = [p for d, p in credits if start <= d <= start + timedelta(days=10)]
        individuals = [p for p in payers if p]
        enough |= len(payers) >= 8
        people |= len(individuals) >= 8 and len(set(individuals)) >= 6
    return len(credits), enough, people


def measure(bank, labels):
    dates = {tx["tx_id"]: tx["date"] for tx in bank["transactions"]}
    totals = Counter()
    reasons = set()
    for row in bank["alerts"]:
        reviewed = row["review_date"]
        paid = dates[row["triggered_transactions"][-1]]
        expected = labels[row["alert_id"]]["reasons"]
        reasons.update(expected)
        totals["alerts"] += 1
        totals["rm12"] += row["rule_id"] == "RM-12"
        totals["funnel"] += "funnel_activity" in expected
        totals["multi"] += len(expected) >= 2
        totals["june_last"] += reviewed == "2026-06-30"
        totals["july_first"] += reviewed == CUTOFF
        totals["crossover"] += paid < CUTOFF <= reviewed
        if reviewed >= CUTOFF:
            totals["new"] += 1
            totals["new_round_trip"] += "round_tripping" in expected
            count, enough, personal = windows(bank, row)
            totals["max_incoming"] = max(totals["max_incoming"], count)
            totals["raw_window"] += enough
            totals["payer_window"] += personal
    totals["reasons"] = len(reasons)
    return totals


def render(dev, selected):
    lines = [
        "# Where the synthetic bank extends Dev",
        "",
        "The comparison uses bank inputs and expected labels. It contains no agent performance scores.",
        "",
        "| Policy coverage | Dev | Synthetic |",
        "| --- | ---: | ---: |",
        *(f"| {label} | {dev[key]} | {selected[key]} |" for key, label in ROWS.items()),
        "",
        "The credit counts use the 2026 alert edition. The window starts 30 days before the alert and includes the",
        "alert day, matching the ledger query. A span can have up to ten elapsed days under OP-19. A qualifying span",
        "counts once per alert. Accounts of the same person count as one sender.",
        "",
        "The personal credit row tests only the numeric and payer-type conditions. The full rule also examines",
        "relationships, the timing and volume of outflows, and the KYC description. The expected reason row uses the",
        "reference key. The policy crossover compares the final triggering debit with the review date.",
        "",
        "Dev already exercises both alert editions. The gap is the exact changeover and payments reviewed under a",
        "different edition. The new queue also stresses RM-12, multiple possible outflows, and combined reason codes.",
        "These frequencies reflect a targeted stress test. They should not be treated as a random sample.",
    ]
    return "\n".join(lines) + "\n"


def main():
    def metrics(data, key):
        return measure(json.loads(data.read_text()), json.loads(key.read_text()))

    dev = metrics(ROOT / "data/dev/dataset.json", ROOT / "feedback/dev_labels.json")
    selected = metrics(HOME / "data/dataset.json", HOME / "private/labels.json")
    print(render(dev, selected), end="")


if __name__ == "__main__":
    main()
