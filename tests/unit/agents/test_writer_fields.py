"""The writer gets the listed findings and nothing else."""

import json

from pydantic import BaseModel

from aml_agent.adapters.fakes import FakeModelClient
from aml_agent.agents.case_writer import CaseWriter, writer_input, writing_evidence
from aml_agent.agents.policy_review import CaseSources, labelled
from aml_agent.agents.writer_fields import WRITER_FIELDS, only
from aml_agent.contracts import CaseFacts, Source
from tests.unit.agents._writing import PROMPTS, outage, prose_for_outage, review_for
from tests.unit.policy._facts import POLICIES, decision

LEFT_OUT = {
    "editions.editions.text_fingerprint",
    "flow.funnel.credits",
    "flow.funnel.debits",
    "ownership.party_requests.name_forms",
    "screening.parties.attempts.name_key",
    "screening.parties.attempts.at",
    "screening.articles.expected_age",
    "documents.documents.reading.confirmed_by",
}
"""A new field in the case facts fails the test below until someone lists it here or in `WRITER_FIELDS`."""


def _models(annotation):
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return [annotation]
    return [model for part in getattr(annotation, "__args__", ()) for model in _models(part)]


def _compare(model, fields, path=""):
    """The fields of the contract that the list leaves out, and the listed ones the contract doesn't have."""
    names = set(model.model_fields)
    if model.__name__ == "Hop":
        names = {"amount_usd" if name == "amount" else name for name in names}  # renamed for the model calls
    left, unknown = {path + name for name in names - fields.keys()}, {path + name for name in fields.keys() - names}
    for name, inner in fields.items():
        if inner is not None and name in model.model_fields:
            [below] = _models(model.model_fields[name].annotation)
            more = _compare(below, inner, f"{path}{name}.")
            left, unknown = left | more[0], unknown | more[1]
    return left, unknown


def test_every_case_field_is_either_sent_or_left_out_on_purpose():
    assert _compare(CaseFacts, WRITER_FIELDS) == (LEFT_OUT, {"review_failures"})


async def test_writer_call_holds_only_the_listed_findings():
    facts = outage()
    answer = decision(facts)
    review = review_for(answer)
    model = FakeModelClient({"case_writer": [prose_for_outage()]})

    await CaseWriter(model, PROMPTS).write(facts, answer, review, CaseSources(POLICIES))

    sent = json.loads(next(b.content.text for b in model.calls[0].data if b.label == "findings"))
    [party] = sent["screening"]["parties"]
    assert party["attempts"] == [{"n": n, "http_status": 503} for n in (1, 2, 3)]


def test_search_id_is_in_no_part_of_the_writers_call():
    """The service makes up a new one each time, so one left behind would change the call on every run."""
    facts = outage()
    [party] = facts.screening.parties
    attempts = tuple(a.model_copy(update={"search_id": f"scr_{a.n}"}) for a in party.attempts)
    screening = facts.screening.model_copy(update={"parties": (party.model_copy(update={"attempts": attempts}),)})
    facts = facts.model_copy(update={"screening": screening})
    answer = decision(facts)
    [verdict, *others] = answer.verdicts
    source = Source(system="screening", record_id="scr_1", as_of=None, retrieved_at="2026-08-03T09:00:00Z")
    answer = answer.model_copy(update={"verdicts": (verdict.model_copy(update={"evidence": (source,)}), *others)})

    blocks = labelled(writer_input(facts, answer, review_for(answer)), "ALR-W001")

    assert [label for label, block in blocks.items() if "scr_" in block.text] == []


def test_cutting_the_findings_leaves_the_reviewers_evidence_whole():
    facts = outage()
    answer = decision(facts)
    evidence = writing_evidence(facts, answer, review_for(answer))

    only(evidence["findings"], WRITER_FIELDS)

    assert "name_key" in evidence["findings"]["screening"]["parties"][0]["attempts"][0]
