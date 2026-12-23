"""What one alert's trace adds up to."""

from decimal import Decimal

from aml_agent.observability.summary import summarize
from tests.unit.observability._runs import (
    bank_call,
    failed_check,
    model_call,
    review,
    saved,
    second_read,
)


# ---------- cost ----------
def test_summary_cost_is_the_sum_of_the_model_calls():
    summary = summarize([model_call("0.10"), bank_call(), model_call("0.025")])

    assert summary.cost_usd == Decimal("0.125")


def test_summary_counts_the_model_calls_with_no_known_cost():
    summary = summarize([model_call("0.10"), model_call(error="ModelRefused"), model_call(None)])

    assert (summary.model_calls, summary.unpriced_calls) == (3, 2)


def test_summary_counts_the_calls_the_fallback_answered_out_of_those_answered():
    summary = summarize([model_call(), model_call(fallback=True), model_call(error="ModelUnavailable")])

    assert (summary.fallback_calls, summary.answered_calls) == (1, 2)


# ---------- the note ----------
def test_summary_note_is_code_built_when_code_wrote_the_one_that_passed():
    summary = summarize([review("facts"), review("facts"), review("facts"), review(code_built=True)])

    assert summary.code_built is True


def test_summary_note_is_not_code_built_when_the_writers_passed():
    summary = summarize([review("facts"), review()])

    assert summary.code_built is False


def test_summary_note_after_a_restart_is_the_last_one_that_passed():
    summary = summarize([review(code_built=True), review()])

    assert summary.code_built is False


def test_summary_counts_a_rejected_draft_once_per_check():
    summary = summarize([review("facts", "facts", "quotes"), review("facts"), review()])

    assert dict(summary.rejections) == {"facts": 2, "quotes": 1}


# ---------- checks ----------
def test_summary_names_each_failed_check():
    assert summarize([failed_check("flow_incomplete")]).problems == ("flow_incomplete",)


def test_summary_names_a_second_read_that_disagrees():
    assert summarize([second_read(agrees=False)]).problems == ("reads_disagree",)


def test_summary_of_a_second_read_that_agrees_has_no_problem():
    assert summarize([second_read(agrees=True)]).problems == ()


def test_summary_names_each_policy_whose_text_is_not_the_reviewed_one():
    editions = [{"policy_id": "POL-A", "status": "known"}, {"policy_id": "POL-B", "status": "changed"}]

    summary = summarize([saved("editions", {"result": {"editions": editions}})])

    assert summary.policy_warnings == ("POL-B changed",)


def test_summary_of_a_saved_step_in_another_shape_has_no_problem():
    assert summarize([saved("decision", "not an object")]).problems == ()


# ---------- agents ----------
def test_summary_time_of_an_agent_counts_calls_side_by_side_once():
    calls = [bank_call(start=0, seconds=10), bank_call(start=5, seconds=10), bank_call(start=30, seconds=1)]

    assert summarize(calls).agents["flow"].seconds == 16


def test_summary_keeps_each_agents_calls_retries_and_cost_apart():
    summary = summarize([bank_call("flow", retries=2), model_call("0.10", agent="documents")])

    found = {name: (work.calls, work.retries, work.cost_usd) for name, work in summary.agents.items()}
    assert found == {"flow": (1, 2, Decimal(0)), "documents": (1, 0, Decimal("0.10"))}


def test_summary_of_a_saved_step_belongs_to_no_agent():
    assert summarize([failed_check(), review()]).agents == {}
