"""Assemble or verify the private challenge offline. No model client or agent runs here."""

import argparse
import json
import re
from collections import Counter

from . import review, worlds

CLIS = {"astra": "codex", "opus": "claude", "neon": "agy"}


def load_votes(directory, cases):
    votes = {name: {} for name in review.MODELS}
    seen = set()
    expected_policy = review.digest(review.guidelines())
    for name, model in review.MODELS.items():
        for case in cases:
            path = directory / name / (case.aid + ".json")
            if not path.is_file():
                raise ValueError(f"{name} {case.aid} missing")
            row = json.loads(path.read_text())
            checks = {
                "alert_id": case.aid,
                "model": model,
                "provider_cli": CLIS[name],
                "case_hash": review.fingerprint(case),
                "request_hash": review.digest(review.PROMPT),
                "policy_hash": expected_policy,
            }
            for field, expected in checks.items():
                if row.get(field) != expected:
                    raise ValueError(f"{name} {case.aid} inconsistent {field}")
            for field in ("case_receipt", "policy_receipt"):
                value = row.get(field)
                if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{16}", value) or value in seen:
                    raise ValueError(f"{name} {case.aid} invalid or reused {field}")
                seen.add(value)
            if type(row.get("valid")) is not bool:
                raise ValueError(f"{name} {case.aid} missing boolean vote")
            votes[name][case.aid] = row
    return votes


def checksum(obj):
    return review.digest(review.canonical(obj))


def plan_hash(cases):
    return checksum(
        [
            review.PROMPT,
            review.guidelines(),
            list(review.QUOTAS.items()),
            review.PRIORITY,
            review.MODELS,
            [(c.aid, c.family, c.feature, c.world, c.label) for c in cases],
        ]
    )


def check_sessions(cases, votes, receipts):
    """Compare the two actual read-only files and the recorded response for each unique CLI session."""
    seen = set()
    policy = review.guidelines()
    for case in cases:
        packet = review.packet([case])
        for role in review.MODELS:
            record = votes[role][case.aid]
            proof = receipts.get(role, {}).get(case.aid, {})
            session = proof.get("session", "")
            if not re.fullmatch("[a-f0-9]{64}", session) or session in seen:
                raise ValueError(f"{role} {case.aid} invalid or repeated session")
            seen.add(session)
            expected = {
                "case": review.digest(f"{packet}\ncase_receipt = {record['case_receipt']}\n"),
                "policy": review.digest(f"{policy}\npolicy_receipt = {record['policy_receipt']}\n"),
                "vote": checksum(record),
            }
            for key, digest in expected.items():
                if proof.get(key) != digest:
                    raise ValueError(f"{role} {case.aid} session mismatch for {key}")
    return len(seen)


def reviewed_files():
    cases = worlds.build()
    votes = load_votes(review.HOME / "audit", cases)
    sessions = json.loads((review.HOME / "audit/sessions.json").read_text())
    count = check_sessions(cases, votes, sessions)
    files = bundle(cases, votes)
    files["private/selection.json"]["sha256_canonical_json"]["sessions"] = checksum(sessions)
    return files, count


def bundle(cases, votes):
    rejected = {c.aid: failures for c in cases if (failures := review.objections(c, votes))}
    chosen = review.select(cases, votes)
    if len(chosen) != 30:
        raise ValueError(f"Only {len(chosen)} eligible cases. Refusing to pad the queue.")
    bank = worlds.combine(chosen)
    labels = {c.aid: c.label for c in chosen}
    selected = list(labels)
    selection = {
        "selected": selected,
        "reserve": sorted(c.aid for c in cases if c.aid not in rejected and c.aid not in labels),
        "rejected": rejected,
        "totals": {
            "candidates": len(cases),
            "reviewed": {name: len(rows) for name, rows in votes.items()},
            "eligible": len(cases) - len(rejected),
            "selected": len(chosen),
            "by_family": dict(Counter(c.family for c in chosen)),
            "by_disposition": dict(Counter(c.label["disposition"] for c in chosen)),
            "by_reason": dict(Counter(reason for c in chosen for reason in c.label["reasons"])),
        },
        "models": review.MODELS,
        "quotas_escalate_close": {k: list(v) for k, v in review.QUOTAS.items()},
        "priority": {k: [review.INDEX[k][i] for i in order] for k, order in review.PRIORITY.items()},
        "sha256_canonical_json": {
            "dataset": checksum(bank),
            "labels": checksum(labels),
            "reviews": checksum(votes),
            "plan": plan_hash(cases),
        },
        "prompt_sha256": review.digest(review.PROMPT),
        "policy_sha256": review.digest(review.guidelines()),
    }
    pool = {
        c.aid: {
            "feature": c.feature,
            "family": c.family,
            "world_sha256": review.fingerprint(c),
            "expected": c.label,
        }
        for c in cases
    }
    return {
        "data/dataset.json": bank,
        "private/labels.json": labels,
        "private/candidates.json": pool,
        "private/selection.json": selection,
    }


def write_once(root, files):
    for key in files:
        if (root / key).exists():
            raise FileExistsError(root / key)
    for key, data in files.items():
        path = root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False, indent=2)
            stream.write("\n")


def verify(root, files):
    for key, data in files.items():
        if checksum(json.loads((root / key).read_text())) != checksum(data):
            raise ValueError(f"Mismatch in {key}")
    if "data/dataset.json" in files and set((root / "data").iterdir()) != {root / "data/dataset.json"}:
        raise ValueError("Only dataset.json belongs in the bank's data directory")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--create", action="store_true", help="Write once after all independent reviews")
    args = parser.parse_args()
    try:
        files, count = reviewed_files()
        if args.create:
            write_once(review.HOME, files)
        verify(review.HOME, files)
    except (OSError, ValueError) as error:
        raise SystemExit(f"Cannot verify this release. {error}") from None
    counts = files["private/selection.json"]["totals"]
    print(
        f"Verified {count} model sessions and {counts['selected']} cases from {counts['eligible']} eligible candidates."
    )


if __name__ == "__main__":
    main()
