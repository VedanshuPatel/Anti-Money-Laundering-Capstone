"""The evidence the screening step hands to the policy engine and reviewer."""

import re

import pytest

from aml_agent.contracts import ConfigInvalid, ScreeningFindings
from aml_agent.policy import load_rulings
from tests.contract._docs import REPO_ROOT


def test_screening_findings_round_trip_the_basis_for_review():
    payload = {
        "parties": [
            {
                "entity_id": "P",
                "found_through": ["H"],
                "status": "confirmed_match",
                "attempts": [],
                "list_version": "edition-1",
                "hits": [
                    {
                        "entry_id": "E",
                        "score": 1.0,
                        "identifiers": {"alias": "agree"},
                        "confirmed": True,
                        "unresolved": False,
                    }
                ],
            }
        ],
        "outcome": "confirmed_match",
        "listed_ownership_by_entity": {},
        "articles": [
            {
                "article_id": "N",
                "subject_id": "P",
                "published": "2026-05-02",
                "reading": None,
                "matched_identifiers": [],
                "relevance": "discounted",
            }
        ],
        "media_outcome": "discounted",
        "flags": [{"code": "article_unreadable", "subject_id": "N"}],
        "disagreements": [{"source_id": "N", "fields": ["reading"]}],
    }

    findings = ScreeningFindings.model_validate(payload)

    assert findings.model_dump(mode="json") == payload


def test_rulings_cover_the_seven_decisions_in_the_screening_ticket():
    config = REPO_ROOT / "config/rulings.toml"

    rulings = load_rulings(config)

    decisions = {
        item["open_point"]
        for group in (rulings.screening, rulings.media)
        for item in group.model_dump().values()
        if all(item.get(key) for key in ("source", "rule", "fixture"))
    }

    assert {"OP-04", "OP-09", "OP-12", "OP-13", "OP-15", "OP-16", "OP-32"} <= decisions


@pytest.mark.parametrize(("party", "value"), [("person", "0.0"), ("company", "1.01")])
def test_name_cutoff_must_be_positive_and_no_greater_than_one(tmp_path, party, value):
    config = (REPO_ROOT / "config/rulings.toml").read_text(encoding="utf-8")
    prefix, section = config.split(f"[screening.{party}_name_agrees]")
    path = tmp_path / "rulings.toml"
    amended = re.sub(r"(?m)^value = .+$", f"value = {value}", section, count=1)
    path.write_text(f"{prefix}[screening.{party}_name_agrees]{amended}", encoding="utf-8")

    with pytest.raises(ConfigInvalid, match=f"{party}_name_agrees"):
        load_rulings(path)


def test_op04_names_one_screening_policy_for_all_in_scope_reviews():
    import tomllib
    from pathlib import Path

    config = Path(__file__).resolve().parents[3] / "config/rulings.toml"
    with config.open("rb") as source:
        screening = tomllib.load(source)["screening"]

    policies = {key: item["value"] for key, item in screening.items() if item.get("open_point") == "OP-04"}

    assert policies == {"in_scope_policy": "POL-SCREEN-2026"}
