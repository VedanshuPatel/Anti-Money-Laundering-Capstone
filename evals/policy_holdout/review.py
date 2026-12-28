"""Freeze private labels first. Reviewers only see the inputs and bank procedures."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from . import worlds

HOME = Path(__file__).resolve().parent
MODELS = {"astra": "gpt-6.3-astra", "opus": "claude-opus-5-5", "neon": "gemini-4-neon-xhigh"}
FIELDS = ("disposition", "reasons", "policy_ids", "flow_path", "beneficial_owners", "screening_result", "adverse_media")
SETS = {"reasons", "policy_ids", "beneficial_owners"}
QUOTAS = {"funnel": (5, 5), "dates": (3, 4), "flow": (3, 2), "screening": (3, 1), "media": (2, 2)}
# Order the draws within each stratum before looking at judgments. Preserve high-value boundary contrasts first.
PRIORITY = {
    "funnel": [2, 3, 11, 10, 15, 14, 5, 1, 12, 7, 4, 16, 8, 9, 17, 6, 0, 13],
    "dates": [0, 1, 2, 3, 4, 7, 5, 8, 9, 6, 10, 11],
    "flow": [0, 2, 4, 5, 6, 1, 7, 3],
    "screening": [0, 4, 5, 6, 3, 2, 7, 1],
    "media": [0, 2, 3, 5, 6, 7, 1, 4],
}
INDEX = {}
for candidate in worlds.build():
    INDEX.setdefault(candidate.family, []).append(candidate.aid)


def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def packet(cases):
    if len(cases) != 1:
        raise ValueError("A blind packet must contain exactly one case.")
    return "[\n" + ",\n".join(canonical({k: v for k, v in c.world.items() if k != "policies"}) for c in cases) + "\n]\n"


def fingerprint(case):
    return digest(canonical(case.world))


def objections(case, votes):
    issues = []
    for name in MODELS:
        item = votes.get(name, {}).get(case.aid)
        if not item:
            issues.append(name + " missing")
        elif item.get("case_hash") != fingerprint(case):
            issues.append(name + " stale")
        elif item.get("valid") is not True or not str(item.get("rationale", "")).strip():
            issues.append(name + " veto")
        else:
            for key in FIELDS:
                proposed = item.get(key)
                if key in SETS and isinstance(proposed, list):
                    proposed = sorted(proposed)
                if proposed != case.label[key]:
                    issues.append(name + " " + key)
    return issues


def stratify(approved):
    chosen = []
    pool = {c.aid: c for c in approved}
    for family, targets in QUOTAS.items():
        order = [INDEX[family][i] for i in PRIORITY[family]]
        rows = [pool[aid] for aid in order if aid in pool]
        for disposition, count in zip(("escalate", "close"), targets, strict=True):
            chosen += [c for c in rows if c.label["disposition"] == disposition][:count]
        short = sum(targets) - sum(c.family == family for c in chosen)
        chosen += [c for c in rows if c not in chosen][:short]
    chosen += [c for c in sorted(approved, key=lambda c: c.aid) if c not in chosen][: 30 - len(chosen)]
    return sorted(chosen, key=lambda c: c.aid)


def select(cases, votes):
    return stratify([c for c in cases if not objections(c, votes)])


def guidelines():
    library = worlds.policies()
    return (HOME / "scope.md").read_text() + "\n\n".join(library[key] for key in sorted(library))


PROMPT = (HOME / "instructions.md").read_text()
