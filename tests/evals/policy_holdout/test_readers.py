"""Check the isolation of the real reviewer sessions without calling a provider."""

import json

import pytest

from evals.policy_holdout import readers, worlds


@pytest.fixture
def item():
    return worlds.media(0)


def test_prepare_reader_exposes_only_policy_and_one_case(tmp_path, item):
    workspace = readers.prepare(tmp_path, item)

    assert sorted(p.name for p in workspace.iterdir()) == ["case.md", "policy.md"]


def test_prepare_reader_binds_receipts_to_the_session(tmp_path, item):
    first = readers.prepare(tmp_path, item)
    second = readers.prepare(tmp_path, item)

    assert readers.receipts(first) != readers.receipts(second)


def test_a_reader_who_never_read_the_files_cannot_vote(tmp_path, item):
    workspace = readers.prepare(tmp_path, item)

    with pytest.raises(ValueError, match="receipt"):
        readers.parse_response('{"valid":true}', item, workspace)


def test_listed_field_order_does_not_change_blind_result(tmp_path, item):
    workspace = readers.prepare(tmp_path, item)
    response = {
        "alert_id": item.aid,
        "rationale": "Pending indictment with a director match under section 7.",
        "valid": True,
        **readers.receipts(workspace),
        **{k: v for k, v in item.label.items() if k != "evidence_groups"},
    }

    answer = readers.parse_response("```json\n" + json.dumps(response) + "\n```", item, workspace)

    assert answer["alert_id"] == item.aid
