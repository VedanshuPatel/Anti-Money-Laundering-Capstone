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
