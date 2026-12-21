"""Automated checks for AML capstone submissions. Python 3.10+, standard library only.

  python tools/evaluate.py --data data/dev --labels feedback/dev_labels.json \
      --submission submissions.json [--report report.json]

Exit codes: 0 all gates pass, 1 one or more gates fail, 2 input error.

What this checks: decisions, reason codes, traced flow, beneficial owners, screening and media
outcomes, applicable policies, exact-quote citations from sources the alert could access,
required evidence, one follow-up per reason, and a case note. What it does not check: whether a
quote actually supports its claim, the quality of the note, the trace, guardrails, cost, or the
agent workflow. Those are assessed by people.
"""
import argparse
import json
import sys
from pathlib import Path

GATES = {
    "escalation_recall": 0.95,
    "false_alarm_closure_rate": 0.70,
    "reason_micro_f1": 0.85,
    "flow_path_accuracy": 0.90,
    "beneficial_owner_accuracy": 0.85,
    "citation_validity": 0.95,
    "evidence_coverage": 0.85,
}
FIELDS = ["disposition", "reasons", "policy_ids", "flow_path", "beneficial_owners", "screening_result",
          "adverse_media", "citations", "follow_ups", "narrative"]
MIN_QUOTE = 15


def load(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"Input error reading {path}: {exc}")


def source_text(world, alert, sid):
    if sid in world["policies"]:
        return world["policies"][sid]
    if sid in alert["documents"]:
        return world["documents"][sid]
    if sid in world["media"]:
        m = world["media"][sid]
        return m["headline"] + "\n\n" + m["text"]
    return None


def evaluate(world, labels, submissions):
    alerts = {a["alert_id"]: a for a in world["alerts"]}
    errors, by_id = [], {}
    if not isinstance(submissions, list):
        return {"format_errors": ["Submission must be a JSON array."]}
    for item in submissions:
        if not isinstance(item, dict) or not isinstance(item.get("alert_id"), str):
            errors.append("Each entry must be an object with a string alert_id.")
            continue
        if item["alert_id"] in by_id:
            errors.append(f"Duplicate entry for {item['alert_id']}.")
        if item["alert_id"] not in labels:
            errors.append(f"Unknown alert {item['alert_id']}.")
            continue
        by_id[item["alert_id"]] = item

    per_alert = []
    tp = fp = fn = 0
    reason_stats = {}
    cit_total = cit_valid = 0
    for aid, gold in labels.items():
        sub = by_id.get(aid, {})
        alert = alerts[aid]
        checks = {"submitted": aid in by_id}
        checks["fields_present"] = all(f in sub for f in FIELDS)
        checks["disposition"] = sub.get("disposition") == gold["disposition"]
        got_reasons = set(sub.get("reasons") or []) if isinstance(sub.get("reasons"), list) else set()
        want = set(gold["reasons"])
        checks["reasons"] = got_reasons == want
        tp += len(got_reasons & want)
        fp += len(got_reasons - want)
        fn += len(want - got_reasons)
        for r in want | got_reasons:
            s = reason_stats.setdefault(r, {"tp": 0, "fp": 0, "fn": 0})
            s["tp" if r in want and r in got_reasons else "fp" if r in got_reasons else "fn"] += 1
        checks["policy_ids"] = sorted(sub.get("policy_ids") or []) == gold["policy_ids"]
        checks["flow_path"] = sub.get("flow_path") == gold["flow_path"]
        checks["beneficial_owners"] = sorted(sub.get("beneficial_owners") or []) == gold["beneficial_owners"]
        checks["screening_result"] = sub.get("screening_result") == gold["screening_result"]
        checks["adverse_media"] = sub.get("adverse_media") == gold["adverse_media"]
        valid_sources = set()
        citations = sub.get("citations") if isinstance(sub.get("citations"), list) else []
        bad = []
        for c in citations:
            cit_total += 1
            ok = (isinstance(c, dict) and isinstance(c.get("claim"), str) and c["claim"].strip()
                  and isinstance(c.get("quote"), str) and len(c["quote"].strip()) >= MIN_QUOTE)
            text = source_text(world, alert, c.get("source_id")) if ok else None
            if ok and text is not None and c["quote"] in text:
                cit_valid += 1
                valid_sources.add(c["source_id"])
            else:
                bad.append(c.get("source_id") if isinstance(c, dict) else None)
        checks["citations_valid"] = bool(citations) and not bad
        checks["required_evidence"] = all(any(s in valid_sources for s in grp) for grp in gold["evidence_groups"])
        fups = sub.get("follow_ups") if isinstance(sub.get("follow_ups"), list) else []
        checks["follow_ups"] = all(any(isinstance(f, dict) and f.get("reason") == r and isinstance(f.get("question"), str)
                                       and len(f["question"].strip()) >= 15 for f in fups) for r in want)
        checks["narrative"] = isinstance(sub.get("narrative"), str) and len(sub["narrative"].strip()) >= 200
        per_alert.append({"alert_id": aid, "passed": all(checks.values()), "checks": checks,
                          "invalid_citation_sources": bad,
                          **({"typology": gold["typology"]} if "typology" in gold else {})})

    n = len(labels)
    esc = [a for a, g in labels.items() if g["disposition"] == "escalate"]
    ben = [a for a, g in labels.items() if g["disposition"] == "close"]
    got = {a: by_id.get(a, {}).get("disposition") for a in labels}
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 1.0
    acc = lambda key: sum(p["checks"][key] for p in per_alert) / n
    metrics = {
        "escalation_recall": sum(got[a] == "escalate" for a in esc) / len(esc) if esc else 1.0,
        "false_alarm_closure_rate": sum(got[a] == "close" for a in ben) / len(ben) if ben else 1.0,
        "disposition_accuracy": acc("disposition"),
        "reason_micro_f1": 2 * precision * recall / (precision + recall) if precision + recall else 0.0,
        "reason_exact_match": acc("reasons"),
        "flow_path_accuracy": acc("flow_path"),
        "beneficial_owner_accuracy": acc("beneficial_owners"),
        "screening_result_accuracy": acc("screening_result"),
        "adverse_media_accuracy": acc("adverse_media"),
        "policy_selection_accuracy": acc("policy_ids"),
        "citation_validity": cit_valid / cit_total if cit_total else 0.0,
        "evidence_coverage": acc("required_evidence"),
        "follow_up_coverage": acc("follow_ups"),
        "alert_pass_rate": sum(p["passed"] for p in per_alert) / n,
    }
    metrics = {k: round(v, 4) for k, v in metrics.items()}
    gates = {k: {"threshold": t, "value": metrics[k], "passed": metrics[k] >= t} for k, t in GATES.items()}
    per_reason = {r: {**s, "precision": round(s["tp"] / (s["tp"] + s["fp"]), 3) if s["tp"] + s["fp"] else None,
                      "recall": round(s["tp"] / (s["tp"] + s["fn"]), 3) if s["tp"] + s["fn"] else None}
                  for r, s in sorted(reason_stats.items())}
    return {"passed": not errors and all(g["passed"] for g in gates.values()), "format_errors": errors,
            "alerts": n, "submitted": len(by_id), "metrics": metrics, "gates": gates,
            "per_reason": per_reason, "per_alert": per_alert,
            "limitations": "Automated checks do not establish that a quote supports its claim, that the note is sound, "
                           "or that the workflow, guardrails, and monitoring behaved as described."}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", required=True, help="Folder containing dataset.json")
    ap.add_argument("--labels", required=True)
    ap.add_argument("--submission", required=True)
    ap.add_argument("--report")
    a = ap.parse_args()
    world = load(Path(a.data) / "dataset.json")
    report = evaluate(world, load(a.labels), load(a.submission))
    if a.report:
        Path(a.report).write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    if report.get("format_errors") and "metrics" not in report:
        print(json.dumps(report, indent=1))
        return 2
    print(json.dumps({k: report[k] for k in ("passed", "format_errors", "alerts", "submitted", "metrics")}, indent=1))
    for k, g in report["gates"].items():
        print(f"{'PASS' if g['passed'] else 'FAIL'}  {k}: {g['value']} (gate {g['threshold']})")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
