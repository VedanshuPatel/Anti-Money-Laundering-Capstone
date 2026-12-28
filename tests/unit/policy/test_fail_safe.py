"""An alert with a failed check escalates with the code of that check (OP-03, OP-26 to OP-29, C-05)."""

import ast

import pytest

from aml_agent.contracts import Disagreement, Disposition, DocFacts, Flag, SecondRead
from aml_agent.policy import is_fail_safe, with_unseen_parties
from aml_agent.policy.fail_safe import FAIL_SAFE_CODES
from tests.contract._docs import REPO_ROOT
from tests.unit.policy._facts import case, decision, flow, party, reasons, related

NEWS = Flag(code="media_search_incomplete", subject_id="X")
NO_KYC = Flag(code="kyc_unreadable", subject_id="CUST")
UNREAD = DocFacts(doc_id="DOC-1", reading=None)
DISAGREE = Disagreement(source_id="DOC-1", fields=("result",))


def _with_document(facts):
    return facts.model_copy(update={"alert": facts.alert.model_copy(update={"documents": ("DOC-1",)})})


def _with_screening(facts, **changes):
    return facts.model_copy(update={"screening": facts.screening.model_copy(update=changes)})


LISTERS = {"_failed_checks", "_failed_funnel_checks", "_disagreements"}
"""The engine's functions that list failed checks."""


# ---------- one failed check and no other reason ----------
FAILED = [
    pytest.param(_with_screening(case(), flags=(NEWS,)), "adverse_media", id="OP-26-news-search"),
    pytest.param(
        _with_screening(case(), flags=(Flag(code="article_unreadable", subject_id="MED-1"),)),
        "adverse_media",
        id="OP-26-article",
    ),
    pytest.param(
        _with_screening(case(), flags=(Flag(code="article_offence_unclear", subject_id="MED-1"),)),
        "adverse_media",
        id="OP-63-article",
    ),
    pytest.param(_with_document(case(documents=[UNREAD])), "payee_authority", id="OP-27-document"),
    pytest.param(case(flags=[NO_KYC]), "undisclosed_related_party", id="OP-27-kyc"),
    pytest.param(
        case(path=("CUST", "R"), related=[related("R", disclosed=None)]),
        "undisclosed_related_party",
        id="OP-27-disclosure",
    ),
    pytest.param(case(parties=[party("X", "unavailable", (400,))]), "screening_unavailable", id="OP-28-S-11-name"),
    pytest.param(case(parties=[party("X", "unavailable", ())]), "screening_unavailable", id="OP-28-S-12-not-sent"),
    pytest.param(
        case(flow=flow("CUST", "X", stop_reason="incomplete")), "screening_unavailable", id="OP-28-ledger-gap"
    ),
    pytest.param(
        case(flags=[Flag(code="entity_unreadable", subject_id="X")]), "screening_unavailable", id="OP-28-registry-gap"
    ),
    pytest.param(case(disagreements=[DISAGREE]), "payee_authority", id="OP-29-documents"),
    pytest.param(
        _with_screening(case(), disagreements=(Disagreement(source_id="MED-1", fields=("status",)),)),
        "adverse_media",
        id="OP-29-articles",
    ),
    pytest.param(
        case().model_copy(update={"second_reads": (SecondRead(source_id="DOC-1", agrees=False, fields=("result",)),)}),
        "payee_authority",
        id="OP-29-second-read",
    ),
    pytest.param(
        case(flow=flow("CUST", "X", flags=["funnel_ledger_unreadable"])), "funnel_activity", id="OP-03-receipts"
    ),
]


@pytest.mark.parametrize(("facts", "code"), FAILED)
def test_decide_with_a_failed_check_gives_its_code(facts, code):
    assert reasons(facts) == {code}


@pytest.mark.parametrize(("facts", "code"), FAILED)
def test_decide_with_a_failed_check_never_closes(facts, code):
    assert decision(facts).disposition is Disposition.ESCALATE


@pytest.mark.parametrize(("facts", "code"), FAILED)
def test_is_fail_safe_when_only_a_failed_check_gives_the_code(facts, code):
    assert is_fail_safe(decision(facts))


# ---------- with another reason, or several failed checks ----------
def test_decide_with_a_failed_check_and_a_reason_that_holds_keeps_only_the_reason():
    assert reasons(case(related=[related("X")], flags=[NO_KYC])) == {"undisclosed_related_party"}


def test_decide_with_a_failed_news_search_and_a_match_adds_no_news_code():
    facts = _with_screening(case(parties=[party("X")]), flags=(NEWS,))

    assert reasons(facts) == {"sanctions_exposure"}


def test_decide_with_two_failed_checks_gives_both_codes():
    facts = _with_screening(case(flags=[NO_KYC]), flags=(NEWS,))

    assert reasons(facts) == {"undisclosed_related_party", "adverse_media"}


def test_is_fail_safe_is_false_when_a_rule_applies():
    assert not is_fail_safe(decision(_with_screening(case(parties=[party("X")]), flags=(NEWS,))))


def test_is_fail_safe_is_false_for_a_closure():
    assert not is_fail_safe(decision(case()))


# ---------- parties nobody saw ----------
@pytest.mark.parametrize(
    "facts",
    [
        pytest.param(case(flow=flow("CUST", "X", stop_reason="incomplete")), id="ledger-gap"),
        pytest.param(case(flags=[Flag(code="relationships_unreadable", subject_id="X")]), id="registry-gap"),
    ],
)
def test_with_unseen_parties_after_a_gap_reports_screening_as_unavailable(facts):
    assert with_unseen_parties(facts).screening.outcome == "unavailable"


def test_with_unseen_parties_with_every_party_known_keeps_the_outcome():
    assert with_unseen_parties(case()).screening.outcome == "clear"


# ---------- every failed check has a code ----------
def test_every_failed_check_the_engine_lists_has_a_code():
    source = (REPO_ROOT / "src" / "aml_agent" / "policy" / "engine.py").read_text(encoding="utf-8")
    functions = [node for node in ast.parse(source).body if isinstance(node, ast.FunctionDef) and node.name in LISTERS]
    listed = {
        keyword.value.value
        for function in functions
        for node in ast.walk(function)
        if isinstance(node, ast.Call)
        for keyword in node.keywords
        if keyword.arg == "code" and isinstance(keyword.value, ast.Constant)
    }

    assert listed - set(FAIL_SAFE_CODES) == set()
