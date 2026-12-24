"""C-05: a whole alert with a failed check ends with a posted draft. The writer, the reviewer and the rules are real."""

import pytest

from aml_agent.adapters.fakes import FakeBankGateway, FakeClock, FakeModelClient, MemoryJournal, MemoryTraceSink
from aml_agent.contracts import RecordInvalid
from aml_agent.pipeline.alert import AlertPipeline
from aml_agent.prompts.registry import PromptRegistry
from tests.unit.pipeline._cases import ALERT, PROMPTS, answers, reading, world
from tests.unit.pipeline.test_review_pipeline import _grounded, _opinion, _verdict
from tests.unit.policy._config import RULINGS, TABLE

UNREADABLE = RecordInvalid("Record", "X", ("text",))


async def _posted(method=None, **second):
    """The posted draft when every request of one kind fails, and the model calls that were made."""
    bank = FakeBankGateway(world())
    if method:
        bank.fail_next(method, UNREADABLE, times=99)
    model = FakeModelClient(
        {
            **answers(**second),
            "policy_review": [_opinion],
            "case_writer": [],
            "quote_support": [_verdict("supported")],
            "narrative_support": [_grounded],
        }
    )
    journal = MemoryJournal()
    await AlertPipeline(
        bank=bank,
        model=model,
        journal=journal,
        trace=MemoryTraceSink(),
        clock=FakeClock(),
        prompts=PromptRegistry(PROMPTS),
        settings_table=TABLE,
        rulings=RULINGS,
    ).run(ALERT)
    (draft,) = await journal.posted_drafts()
    return draft, [call.prompt.prompt_id for call in model.calls]


BROKEN = [
    pytest.param("search_media", ("adverse_media",), "news search did not finish", id="OP-26-news-search"),
    pytest.param("get_article", ("adverse_media",), "article MED-00001 could not be read", id="OP-26-article"),
    pytest.param("get_document", ("payee_authority",), "document DOC-000001 could not be read", id="OP-27-document"),
    pytest.param("get_kyc", ("funnel_activity",), "KYC profile of CUST could not be read", id="OP-03-kyc"),
    pytest.param(
        "get_relationships", ("funnel_activity", "screening_unavailable"), "registry links", id="OP-28-registry"
    ),
    pytest.param("search_screening", ("screening_unavailable",), "could not be screened", id="OP-28-screening"),
]


@pytest.mark.parametrize(("method", "codes", "said"), BROKEN)
async def test_run_with_a_failed_check_posts_its_code(method, codes, said):
    draft, _ = await _posted(method)

    assert draft.reasons == codes


@pytest.mark.parametrize(("method", "codes", "said"), BROKEN)
async def test_run_with_a_failed_check_says_so_on_the_first_line(method, codes, said):
    draft, _ = await _posted(method)

    assert said in draft.narrative.splitlines()[0]


@pytest.mark.parametrize(("method", "codes", "said"), BROKEN)
async def test_run_with_a_failed_check_says_the_code_is_no_finding(method, codes, said):
    draft, _ = await _posted(method)

    assert "It is not a finding." in draft.narrative.splitlines()[0]


async def test_run_with_a_failed_check_does_not_ask_the_writer():
    _, calls = await _posted("search_media")

    assert "case_writer" not in calls


async def test_run_with_a_registry_gap_reports_screening_as_unavailable():
    draft, _ = await _posted("get_relationships")

    assert draft.screening_result == "unavailable"


# ---------- OP-29: the second read differs ----------
OTHER_READING = reading(kind="customer_explanation", stated_purpose="supplier_invoice")


async def test_run_with_reads_that_disagree_posts_the_code_of_the_document():
    draft, _ = await _posted(second=OTHER_READING)

    assert draft.reasons == ("payee_authority",)


async def test_run_with_reads_that_disagree_names_the_document_and_the_field():
    draft, _ = await _posted(second=OTHER_READING)

    assert "two readings of DOC-000001 did not agree on stated purpose" in draft.narrative.splitlines()[0]
