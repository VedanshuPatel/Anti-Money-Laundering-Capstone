"""The input of a writing call is the same on every run of one case, or its recording is never found (ADR 0006)."""

import json

from aml_agent.agents.policy_review import labelled


def _case(first, second, at="2026-08-03T09:00:00Z"):
    """Two searches, and a decision that names the second as its evidence."""
    return {
        "case_facts": {"attempts": [{"n": 1, "search_id": first, "at": at}, {"n": 2, "search_id": second, "at": at}]},
        "decision": {"evidence": [{"record_id": second, "retrieved_at": at}]},
    }


def test_labelled_with_other_search_ids_and_times_gives_the_same_blocks():
    first = labelled(_case("scr_a", "scr_b"), "ALR-W001")

    assert labelled(_case("scr_c", "scr_d", at="2026-08-04T10:00:00Z"), "ALR-W001") == first


def test_labelled_shows_the_model_no_search_id():
    blocks = labelled(_case("scr_a", "scr_b"), "ALR-W001")

    assert {name: json.loads(block.text) for name, block in blocks.items()} == {
        "case_facts": {"attempts": [{"n": 1}, {"n": 2}]},
        "decision": {"evidence": [{}]},
    }


def test_labelled_keeps_the_id_of_every_other_record():
    blocks = labelled({"decision": {"evidence": [{"record_id": "TX-1"}]}}, "ALR-W001")

    assert json.loads(blocks["decision"].text) == {"evidence": [{"record_id": "TX-1"}]}


def test_labelled_leaves_the_case_facts_it_is_given_unchanged():
    case = _case("scr_a", "scr_b")

    labelled(case, "ALR-W001")

    assert case == _case("scr_a", "scr_b")
