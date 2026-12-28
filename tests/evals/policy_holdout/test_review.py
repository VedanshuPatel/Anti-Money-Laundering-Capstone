"""A case cannot be used on majority vote, missing evidence, or a stale review."""

import copy
import json

import pytest

from evals.policy_holdout import review, worlds


@pytest.fixture
def item():
    return worlds.funnel(0)


@pytest.fixture
def signed(item):
    # This is only a unit-test double for the review reports. Published votes come from the three CLIs.
    return {
        name: {
            item.aid: {
                "case_hash": review.fingerprint(item),
                "valid": True,
                "rationale": "Eight or more receipts from unrelated people contrast with corporate-only KYC.",
                **{k: item.label[k] for k in review.FIELDS},
            }
        }
        for name in review.MODELS
    }


def test_blind_packet_preserves_bank_data(item):
    body = json.loads(review.packet([item]))

    assert body[0] == {k: v for k, v in item.world.items() if k != "policies"}


def test_packet_refuses_a_second_candidate(item):
    with pytest.raises(ValueError, match="one"):
        review.packet([item, worlds.funnel(1)])


def test_review_includes_the_complete_policy_library():
    library = review.guidelines()

    assert all(text in library for text in worlds.policies().values())


def test_blind_packet_excludes_planned_labels(item):
    body = review.packet([item])

    assert not any(k in body for k in ("disposition", "evidence_groups", item.feature, "reasons"))


def test_publish_needs_three_independent_models(item, signed):
    del signed["neon"]

    assert review.objections(item, signed) == ["neon missing"]


@pytest.mark.parametrize("model", ["astra", "opus", "neon"])
def test_a_single_veto_removes_the_candidate(item, signed, model):
    signed[model][item.aid]["valid"] = False

    assert review.objections(item, signed) == [model + " veto"]


def test_proposed_labels_cannot_override_a_different_reader_answer(item, signed):
    signed["opus"][item.aid]["reasons"] = []

    assert review.objections(item, signed) == ["opus reasons"]


def test_correct_flow_order_is_required(item, signed):
    signed["astra"][item.aid]["flow_path"] = list(reversed(item.label["flow_path"]))

    assert review.objections(item, signed) == ["astra flow_path"]


def test_a_changed_ledger_needs_three_new_reads(item, signed):
    revised = copy.deepcopy(item)
    revised.world["transactions"][0]["amount_usd"] += 1

    assert len(review.objections(revised, signed)) == 3


def test_an_exact_agreement_is_eligible(item, signed):
    assert review.objections(item, signed) == []


def test_never_backfill_a_queue_from_unapproved_candidates(item, signed):
    del signed["opus"]

    assert review.select([item], signed) == []


def test_predeclared_quotas_draw_30_without_agent_scores():
    cases = worlds.build()

    selected = review.stratify(cases)

    assert len({c.aid for c in selected}) == 30
