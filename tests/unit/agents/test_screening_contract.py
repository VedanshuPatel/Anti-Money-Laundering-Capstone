"""The evidence the screening step hands to the policy engine and reviewer."""

from aml_agent.contracts import ScreeningFindings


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
    import tomllib
    from pathlib import Path

    config = Path(__file__).resolve().parents[3] / "config/rulings.toml"
    with config.open("rb") as source:
        rulings = tomllib.load(source)

    decisions = {
        item["open_point"]
        for group in ("screening", "media")
        for item in rulings.get(group, {}).values()
        if all(item.get(key) for key in ("source", "rule", "fixture"))
    }

    assert {"OP-04", "OP-09", "OP-12", "OP-13", "OP-15", "OP-16", "OP-32"} <= decisions


def test_legacy_review_includes_all_foreign_payee_beneficial_owners_without_expanding_screening():
    import tomllib
    from pathlib import Path

    config = Path(__file__).resolve().parents[3] / "config/rulings.toml"
    with config.open("rb") as source:
        ruling = tomllib.load(source)["screening"]["legacy_mode"]

    scope = ruling["value"], ruling.get("foreign_payee_owner_review")

    assert scope == ("direct_payee_only", "all_beneficial_owners")


def test_legacy_ruling_excludes_news_from_2025_reviews():
    import tomllib
    from pathlib import Path

    config = Path(__file__).resolve().parents[3] / "config/rulings.toml"
    with config.open("rb") as source:
        ruling = tomllib.load(source)["screening"]["legacy_mode"]

    review_news = ruling.get("review_news")

    assert review_news is False
