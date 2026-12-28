"""The scorer, the live bank format and the coverage contract for a fresh challenge."""

import json
from collections import Counter
from datetime import date
from pathlib import Path

import pytest
from repo_checks.dev_wording import check_text, dev_runs
from tools.runtime import screen

from evals.policy_holdout import worlds

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def candidates():
    return worlds.build()


def test_build_precommits_extra_cases_in_every_stratum(candidates):
    actual = Counter(c.family for c in candidates)

    assert actual == {"funnel": 18, "dates": 12, "flow": 8, "screening": 8, "media": 8}


def test_build_preserves_the_official_bank_collections(candidates):
    expected = set(json.loads((ROOT / "data/dev/dataset.json").read_text()))

    assert set(worlds.combine(candidates)) == expected


def test_build_produces_distinct_inputs(candidates):
    identifiers = {c.aid for c in candidates}

    assert len(identifiers) == len(candidates)


def test_entity_names_cannot_identify_another_case(candidates):
    names = [e["name"] for e in worlds.combine(candidates)["entities"].values()]

    assert len(set(names)) == len(names)


def test_alerts_have_one_customer_debit_as_the_last_trigger(candidates):
    assert [c.aid for c in candidates if not _debit(c)] == []


def _debit(c):
    a = c.world["alerts"][0]
    trigger = a["triggered_transactions"][-1]
    rows = {row["tx_id"]: row for row in c.world["transactions"]}
    debit = rows[trigger]
    return debit["from_account"] == a["account_id"] and debit["date"] <= a["alert_date"] <= a["review_date"]


def test_policy_is_chosen_from_review_date(candidates):
    assert [c.aid for c in candidates if c.label["policy_ids"] != _policy_ids(c)] == []


def _policy_ids(c):
    day = date.fromisoformat(c.world["alerts"][0]["review_date"])
    edition = "POL-ALERT-2026" if day >= date(2026, 7, 1) else "POL-ALERT-2025"
    return [edition, "POL-SCREEN-2026"]


def test_build_includes_both_sides_of_the_policy_boundary(candidates):
    dates = {c.world["alerts"][0]["review_date"] for c in candidates}

    assert {"2026-06-30", "2026-07-01"} <= dates


def test_rm12_occurs_only_under_its_effective_edition(candidates):
    rows = [c for c in candidates if c.world["alerts"][0]["rule_id"] == "RM-12"]

    assert {c.label["policy_ids"][0] for c in rows} == {"POL-ALERT-2026"}


def test_every_ledger_and_ownership_reference_is_in_the_same_case(candidates):
    assert [c.aid for c in candidates if not _referential(c)] == []


def _referential(c):
    d = c.world
    entities = set(d["entities"])
    accounts = set(d["accounts"])
    a = d["alerts"][0]
    links = {owner["owner_id"] for e in d["entities"].values() for owner in e.get("owners", [])}
    links.update(person for e in d["entities"].values() for person in e.get("directors", []))
    links.update(row["holder_id"] for row in d["accounts"].values())
    links.update(c.label["flow_path"] + c.label["beneficial_owners"])
    source_ids = set(d["policies"]) | set(d["media"]) | set(d["documents"])
    txs = {t[key] for t in d["transactions"] for key in ("from_account", "to_account")}
    sources = {s for group in c.label["evidence_groups"] for s in group}
    return (
        links <= entities
        and txs <= accounts
        and sources <= source_ids
        and a["customer_id"] in d["kyc"]
        and set(a["documents"]) == set(d["documents"])
        and a["account_id"] in accounts
    )


def test_merged_banks_cannot_introduce_new_search_hits(candidates):
    combined = worlds.combine(candidates)

    assert [c.aid for c in candidates if _cross_hits(c, combined)] == []


def _cross_hits(c, combined):
    others = [
        v for v in combined["screening_list"] if v["entry_id"] not in {e["entry_id"] for e in c.world["screening_list"]}
    ]
    articles = [a["headline"] + " " + a["text"] for k, a in combined["media"].items() if k not in c.world["media"]]
    for entity in c.world["entities"].values():
        name = entity["name"]
        if screen(others, name) or any(name.lower() in t.lower() for t in articles):
            return True
    return False


def _passages(d):
    return [
        *d["documents"].values(),
        *(a["narrative"] for a in d["alerts"]),
        *(a[field] for a in d["media"].values() for field in ("headline", "text")),
    ]


def test_build_does_not_copy_five_word_runs_from_dev(candidates):
    dev = json.loads((ROOT / "data/dev/dataset.json").read_text())
    forbidden = dev_runs(_passages(dev), dev["policies"].values())

    problems = [msg for case in candidates for s in _passages(case.world) for msg in check_text(s, case.aid, forbidden)]

    assert problems == []


def test_labels_never_appear_in_the_served_world(candidates):
    data = json.dumps(worlds.combine(candidates))

    assert '"evidence_groups"' not in data


def test_all_bank_policy_text_is_identical_to_dev():
    dev = json.loads((ROOT / "data/dev/dataset.json").read_text())

    assert worlds.policies() == dev["policies"]


def test_bank_entities_do_not_reuse_any_dev_names(candidates):
    dev = json.loads((ROOT / "data/dev/dataset.json").read_text())
    original = {row["name"].casefold() for row in dev["entities"].values()}

    generated = {row["name"].casefold() for row in worlds.combine(candidates)["entities"].values()}

    assert generated.isdisjoint(original)


def populated_ids(bank):
    ids = {key for table in ("accounts", "entities", "documents", "media", "kyc") for key in bank[table]}
    for table, field in (("alerts", "alert_id"), ("transactions", "tx_id"), ("screening_list", "entry_id")):
        ids.update(row[field] for row in bank[table])
    return ids


def test_synthetic_identifiers_do_not_overlap_with_dev(candidates):
    dev = json.loads((ROOT / "data/dev/dataset.json").read_text())

    reused = populated_ids(dev) & populated_ids(worlds.combine(candidates))

    assert reused == set()
