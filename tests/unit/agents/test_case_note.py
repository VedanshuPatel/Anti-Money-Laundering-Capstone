"""BP-09 factual paragraphs must survive writer fallback without changing the verdict."""

import pytest

from aml_agent.agents.case_writer import build_draft
from aml_agent.agents.policy_review import CaseSources
from aml_agent.contracts import Flag, PolicyGap
from tests.unit.agents._writing import outage, review_for
from tests.unit.policy._facts import POLICIES, case, decision, party, related, source

SOURCES = CaseSources(POLICIES)


def _draft(facts, *, sources=SOURCES, review=None, prose=None):
    answer = decision(facts)
    return build_draft(facts, answer, review or review_for(answer), sources, prose=prose)


def _difference(day):
    return case(
        day,
        alert_date="2026-03-01",
        kyc_differences=[
            {"subject_id": "OWNER-X", "relation": "owner", "kind": "pct_differs", "kyc_pct": 20, "registry_pct": 30}
        ],
        as_of_dates=[{**source("REG-X"), "as_of": "2026-02-10"}, {**source("KYC-Y", "kyc"), "as_of": "2025-10-11"}],
    )


# ---------- Timeline ----------
def test_note_keeps_each_dated_transfer_on_one_short_line():
    facts = case(path=("CUST", "FIRST", "LAST"))

    note = _draft(facts).narrative

    assert [line for line in note.splitlines() if "TX-" in line] == [
        "2026-07-10 (TX-1) NMB-1 → NMB-2 (FIRST), USD 1000.00.",
        "2026-07-10 (TX-2) NMB-2 → NMB-3 (LAST), USD 1000.00.",
    ]


# ---------- B-08 and OP-25 ----------
def test_note_groups_record_dates_only_for_the_same_source_and_date():
    facts = case(
        as_of_dates=[
            {**source("CUST", "kyc"), "as_of": "2026-01-16"},
            {**source("REG-X"), "as_of": "2026-01-16"},
            {**source("REG-Y"), "as_of": "2026-03-01"},
            {**source("REG-Z"), "as_of": "2026-01-16"},
        ]
    )

    note = _draft(facts).narrative

    assert [line for line in note.splitlines() if "as of" in line] == [
        "KYC as of 2026-01-16 (CUST).",
        "Registry as of 2026-01-16 (REG-X, REG-Z).",
        "Registry as of 2026-03-01 (REG-Y).",
    ]


def test_registry_discrepancy_on_first_effective_day_recommends_refresh_even_on_closure():
    facts = _difference("2026-04-01")

    draft = _draft(facts)

    assert (
        draft.disposition,
        draft.reasons,
        draft.follow_ups,
        "KYC refresh" in draft.narrative,
        "POL-KYC-REFRESH-2026" in draft.narrative,
    ) == ("close", (), (), True, True)


def test_refresh_note_names_customer_discrepancy_and_dated_registry_source():
    facts = _difference("2026-08-09")

    note = _draft(facts).narrative

    assert all(detail in note for detail in ("CUST", "REG-X", "OWNER-X", "20%", "30%", "2026-02-10", "2025-10-11"))


def test_routing_before_the_refresh_procedure_keeps_aml_without_citing_future_policy():
    facts = case("2026-03-31", alert_date="2026-03-01", related=[related("X")])

    draft = _draft(facts)

    assert (
        "AML Investigations" in draft.follow_ups[0].question,
        "POL-KYC-REFRESH-2026" in draft.model_dump_json(),
    ) == (True, False)


def test_kyc_discrepancy_before_effective_date_stays_in_note_without_a_refresh():
    facts = _difference("2026-03-31")

    note = _draft(facts).narrative

    assert ("OWNER-X" in note, "refresh" in note.lower()) == (True, False)


@pytest.mark.parametrize(
    ("kind", "evidence"),
    [
        pytest.param("registry_only", "The registry lists X (owner) but KYC omits it.", id="registry-only"),
        pytest.param("kyc_only", "KYC lists X (owner) but the registry omits it.", id="kyc-only"),
        pytest.param("pct_differs", "disagree on the ownership percentage for X (owner).", id="missing-share"),
    ],
)
def test_note_describes_incomplete_ownership_evidence_without_inventing_a_share(kind, evidence):
    difference = {"subject_id": "X", "relation": "owner", "kind": kind, "kyc_pct": None, "registry_pct": None}
    facts = case(kyc_differences=[difference])

    note = _draft(facts).narrative

    assert evidence in note


# ---------- Screening ----------
def test_note_prints_shared_clear_search_details_once():
    facts = case(parties=[party("X", "clear"), party("Y", "clear")])

    note = _draft(facts).narrative

    assert "Searches for X, Y were clear on list L1. Each returned 200 on 2026-12-21 (attempt #1)." in note


def test_note_groups_retries_without_losing_any_http_result():
    facts = outage()

    note = _draft(facts).narrative

    assert "Search for X was unavailable on list L1. 2026-12-21 #1 (503), #2 (503), #3 (503)." in note


@pytest.mark.parametrize(
    ("change", "detail"),
    [
        pytest.param({"name_key": "alternate"}, "2026-12-21 (alternate) #1 (200)", id="different-name"),
        pytest.param({"at": "2026-12-22T00:00:00Z"}, "2026-12-22 #1 (200)", id="different-date"),
    ],
)
def test_clear_searches_keep_case_specific_attempts_separate(change, detail):
    other = party("Y", "clear")
    other["attempts"][0].update(change)
    facts = case(parties=[party("X", "clear"), other])

    note = _draft(facts).narrative

    assert f"Search for Y was clear on list L1. {detail}." in note


def test_clear_searches_keep_the_initial_timeout_when_a_retry_succeeds():
    facts = case(parties=[party("X", "clear"), party("Y", "clear", (None, 200))])

    note = _draft(facts).narrative

    assert "Search for Y was clear on list L1. 2026-12-21 #1 (no response), #2 (200)." in note


def test_discounted_hit_names_only_the_conflicting_identifiers():
    hit = {"entry_id": "LIST-X", "score": 1.0, "identifiers": {"name": "agree", "jurisdiction": "differ"}}
    target = {**party("X", "possible_match_discounted"), "hits": [hit]}
    facts = case(parties=[target], outcome="possible_match_discounted")

    note = _draft(facts).narrative

    assert "Entry LIST-X differs on jurisdiction." in note


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        pytest.param("screening_person_name_differs", "X matched on birth date and nationality", id="different-name"),
        pytest.param("screening_unresolved", "Unresolved candidate X.", id="missing-identifiers"),
    ],
)
def test_note_preserves_the_reason_an_identity_needs_attention(code, expected):
    facts = case()
    flag = Flag(code=code, subject_id="X")
    screening = facts.screening.model_copy(update={"flags": (flag,)})

    note = _draft(facts.model_copy(update={"screening": screening})).narrative

    assert expected in note


# ---------- V-01 ----------
@pytest.mark.parametrize("day", ["2026-06-30", "2026-07-01"], ids=["2025-edition", "2026-edition"])
def test_verified_roles_clause_preserves_gap_and_engine_answer(day):
    facts = outage(day)
    answer = decision(facts)
    policy = next(p for p in POLICIES if p.policy_id == answer.policy_ids[0])
    quote = next(line for line in policy.text.text.splitlines() if "No investigator may file" in line)
    point = "Who may contact the customer for missing details?"
    review = review_for(answer, gaps=(PolicyGap(code=None, point=point, quote=quote),))

    gap = _draft(facts, review=review).narrative.splitlines()[1]

    assert (quote in gap, point in gap, "escalate" in gap) == (True, True, True)


def test_verified_dispute_does_not_let_a_report_claim_into_the_note():
    facts = outage()
    answer = decision(facts)
    quote = "No investigator may file a Suspicious Activity Report"
    review = review_for(answer, dispute=True, quote=quote)
    check = next(item for item in review.checks if item.view == "dispute")
    claim = "A SAR was filed yesterday."
    review = review.model_copy(
        update={"checks": tuple(c.model_copy(update={"reason": claim}) if c == check else c for c in review.checks)}
    )

    dispute = _draft(facts, review=review).narrative.splitlines()[1]

    assert (quote in dispute, "applies" in dispute, claim in dispute) == (True, True, False)


# ---------- Authority evidence ----------
def _authority_case(empty_reading, supplied_by="customer", valid_until="2026-08-15"):
    from aml_agent.contracts import DocFacts, DocReading, Document

    def field(value, quote):
        return {"value": value, "quote": quote}

    invoice = "Invoice number INV-123."
    record = {
        **empty_reading.model_dump(),
        "kind": field("callback_record", "Telephone verification record."),
        "result": field("confirmed", "Supplier confirmed the payment details."),
        "made_by": field("bank", "The bank made this record."),
        "supplied_by": field(supplied_by, f"The {supplied_by} supplied this record."),
        "confirmed_by": field("A. Director", "A. Director confirmed by phone."),
        "confirmed_by_role": field("supplier", "A. Director acted for the supplier."),
        "contact_source": field("details_on_file", "The bank used the number on file."),
        "made_on": field("2026-07-01", "Record made on 2026-07-01."),
        "valid_from": field("2026-07-02", "Valid from 2026-07-02."),
        "valid_until": field(valid_until, f"Valid until {valid_until}."),
        "invoice_numbers": [field("INV-123", invoice)],
        "account_numbers": [field("NMB-2", "Pay into account NMB-2.")],
    }
    bill = {
        **empty_reading.model_dump(),
        "kind": field("invoice", "Commercial invoice."),
        "invoice_numbers": record["invoice_numbers"],
    }
    facts = case(
        documents=(
            DocFacts(doc_id="BILL", reading=DocReading.model_validate(bill)),
            DocFacts(doc_id="CALL", reading=DocReading.model_validate(record)),
        ),
        account_found_in=["CALL"],
    )
    facts = facts.model_copy(update={"alert": facts.alert.model_copy(update={"documents": ("BILL", "CALL")})})
    passages = [item["quote"] for item in record.values() if isinstance(item, dict) and item["quote"]]
    docs = [
        Document.model_validate({"doc_id": "BILL", "text": "Commercial invoice. " + invoice}),
        Document.model_validate({"doc_id": "CALL", "text": " ".join([*passages, invoice, "Pay into account NMB-2."])}),
    ]
    return facts, CaseSources(POLICIES, documents=docs)


def test_customer_supplied_callback_explains_why_confirmation_did_not_prove_authority(empty_reading):
    facts, sources = _authority_case(empty_reading)

    draft = _draft(facts, sources=sources)

    assert (
        draft.reasons,
        "bank" in draft.narrative.lower(),
        "supplied by the customer" in draft.narrative,
        "independent" in draft.narrative,
    ) == (("payee_authority",), True, True, True)


def test_callback_citations_cover_provenance_contact_and_payment_window(empty_reading):
    facts, sources = _authority_case(empty_reading)

    draft = _draft(facts, sources=sources)
    quotes = {c.quote for c in draft.citations if c.source_id == "CALL"}

    assert {
        "The bank made this record.",
        "The customer supplied this record.",
        "The bank used the number on file.",
        "Valid from 2026-07-02.",
        "Valid until 2026-08-15.",
        "Supplier confirmed the payment details.",
    } <= quotes


def test_expiry_is_visible_when_an_independent_confirmation_predates_payment(empty_reading):
    facts, sources = _authority_case(empty_reading, supplied_by="bank", valid_until="2026-07-09")

    note = _draft(facts, sources=sources).narrative

    assert all(detail in note for detail in ("2026-07-02", "2026-07-09", "expired", "2026-07-10"))


def _withdrawn_authority(empty_reading):
    from aml_agent.contracts import DocFacts, DocReading, Document

    facts, sources = _authority_case(empty_reading, supplied_by="bank")
    text = (
        "Bank callback record. On 2026-07-05 the bank called the number on file. "
        "The supplier withdrew authority for INV-123 to NMB-2."
    )

    def field(value):
        return {"value": value, "quote": text}

    values = {
        **empty_reading.model_dump(),
        "kind": field("callback_record"),
        "made_by": field("bank"),
        "made_on": field("2026-07-05"),
        "contact_source": field("details_on_file"),
        "result": field("withdrawn"),
        "invoice_numbers": [field("INV-123")],
        "account_numbers": [field("NMB-2")],
    }
    withdrawal = DocFacts(doc_id="STOP", reading=DocReading.model_validate(values))
    docs = (*facts.documents.documents, withdrawal)
    updated = case(documents=docs, account_found_in=["CALL", "STOP"])
    alert = facts.alert.model_copy(update={"documents": ("BILL", "CALL", "STOP")})
    record = Document.model_validate({"doc_id": "STOP", "text": text})
    return updated.model_copy(update={"alert": alert}), CaseSources(POLICIES, [*sources.documents, record])


def test_note_names_the_deciding_record_in_an_authority_conflict(empty_reading):
    facts, sources = _withdrawn_authority(empty_reading)

    note = _draft(facts, sources=sources).narrative

    assert "CALL supported payment and STOP opposed it. The deciding record was STOP." in note


# ---------- Timeline, searches and re-reads ----------
def test_timeline_mentions_the_other_qualifying_transfer():
    facts = case()
    hop = facts.flow.hops[0].model_copy(update={"other_candidates": ("TX-ALTERNATE",)})
    facts = facts.model_copy(update={"flow": facts.flow.model_copy(update={"hops": (hop,)})})

    draft = _draft(facts)

    assert "TX-ALTERNATE" in draft.narrative


def test_media_outage_is_visible_on_the_opening_line_with_none_outcome():
    facts = outage()
    flag = Flag(code="media_search_incomplete", subject_id="X")
    facts = facts.model_copy(update={"screening": facts.screening.model_copy(update={"flags": (flag,)})})

    draft = _draft(facts)

    assert (draft.adverse_media, "news search did not finish" in draft.narrative.splitlines()[0].lower()) == (
        "none",
        True,
    )


def test_related_alerts_include_only_other_ids_for_the_same_customer():
    from aml_agent.contracts import AlertQueue, AlertSummary

    facts = case()
    current = AlertSummary.model_validate(facts.alert.model_dump())
    other = current.model_copy(update={"alert_id": "ALR-B09"})
    foreign = current.model_copy(update={"alert_id": "FOREIGN", "customer_id": "OTHER"})
    queue = AlertQueue(alerts=(current, other, foreign, other))

    note = _draft(facts, sources=CaseSources(POLICIES, queue=queue)).narrative

    assert [line for line in note.splitlines() if "queued alert" in line] == [
        "Other queued alerts for CUST include ALR-B09."
    ]


@pytest.mark.parametrize(
    ("identifiers", "city", "status", "expected"),
    [
        pytest.param(("name", "age"), None, "charged", True, id="only-age"),
        pytest.param(("name", "age"), "Other City", "charged", False, id="city-differs"),
        pytest.param(("name", "age"), None, "withdrawn", False, id="withdrawn-without-city"),
        pytest.param(("name", "age", "city"), "Dublin", "withdrawn", False, id="identified-withdrawn"),
    ],
)
def test_news_note_distinguishes_insufficient_identification_from_resolved_charges(identifiers, city, status, expected):
    from aml_agent.contracts import ArticleFacts
    from tests.unit.agents._articles import story

    article, reading = story(city=city, status=status)
    item = ArticleFacts.model_validate(
        {
            "article_id": article.article_id,
            "subject_id": "X",
            "reading": reading,
            "matched_identifiers": identifiers,
            "relevance": "discounted",
        }
    )
    facts = case(articles=[item], media_outcome="discounted")

    note = _draft(facts, sources=CaseSources(POLICIES, articles=[article])).narrative

    assert ("unresolved lead" in note.lower()) == expected


def test_second_read_conflicts_escalate_with_the_codes_they_leave_open():
    from aml_agent.contracts import Disagreement

    facts = case(disagreements=[Disagreement(source_id="DOC-X", fields=("valid_until",))])
    article = Disagreement(source_id="NEWS-X", fields=("allegation",))
    facts = facts.model_copy(update={"screening": facts.screening.model_copy(update={"disagreements": (article,)})})

    draft = _draft(facts)

    assert draft.reasons == ("payee_authority", "adverse_media")


@pytest.mark.parametrize(
    "recommendation", ["Request a KYC refresh under POL-KYC-REFRESH-2026.", "Request a KYC refresh."]
)
def test_writer_cannot_insert_a_refresh_policy_before_its_effective_date(recommendation):
    from tests.unit.agents._writing import prose_for_outage

    facts = outage("2026-03-31")
    prose = prose_for_outage().model_copy(update={"next_check": recommendation})

    draft = _draft(facts, prose=prose)

    assert "refresh" not in draft.model_dump_json().lower()


def test_note_applies_2026_supplier_letter_wording_for_new_edition_using_2026_rules():
    from aml_agent.agents.case_note import _uses_2026_alert_rules
    from aml_agent.contracts import Decision, Disposition, ReasonCode, Verdict, VerdictStatus

    verdict = Verdict(
        code=ReasonCode.PAYEE_AUTHORITY,
        rule_id="POL-ALERT-2026.payee_authority",
        status=VerdictStatus.APPLIES,
        inputs={},
        evidence=(),
    )
    future_decision = Decision(
        policy_ids=("POL-ALERT-2027", "POL-SCREEN-2026"),
        verdicts=(verdict,),
        reasons=(ReasonCode.PAYEE_AUTHORITY,),
        disposition=Disposition.ESCALATE,
        failed_checks=(),
        flags=(),
        required_citations=(),
    )

    assert _uses_2026_alert_rules(future_decision) is True


def test_uses_2026_alert_rules_falls_back_to_policy_ids_when_verdicts_have_no_alert_rule():
    from aml_agent.agents.case_note import _uses_2026_alert_rules
    from aml_agent.contracts import Decision, Disposition

    decision_without_alert_verdicts = Decision(
        policy_ids=("POL-ALERT-2026", "POL-SCREEN-2026"),
        verdicts=(),
        reasons=(),
        disposition=Disposition.CLOSE,
        failed_checks=(),
        flags=(),
        required_citations=(),
    )

    assert _uses_2026_alert_rules(decision_without_alert_verdicts) is True


def test_registry_discrepancy_uses_newer_kyc_refresh_policy_id_in_force():
    from aml_agent.contracts import Policy, UntrustedText

    facts = _difference("2027-04-01")
    newer = Policy(
        policy_id="POL-KYC-REFRESH-2027",
        text=UntrustedText(text="Effective 2027-01-01.\n\nRecommend a KYC refresh.", source_id="POL-KYC-REFRESH-2027"),
    )
    policies = (*(p for p in POLICIES if not p.policy_id.startswith("POL-KYC-REFRESH-")), newer)

    draft = _draft(facts, sources=CaseSources(policies))

    assert "POL-KYC-REFRESH-2027" in draft.narrative


def test_undisclosed_related_party_routes_under_newer_kyc_refresh_policy_id():
    from aml_agent.contracts import Policy, UntrustedText

    facts = case("2027-04-01", alert_date="2027-03-01", related=[related("X")])
    newer = Policy(
        policy_id="POL-KYC-REFRESH-2027",
        text=UntrustedText(text="Effective 2027-01-01.\n\nRecommend a KYC refresh.", source_id="POL-KYC-REFRESH-2027"),
    )
    policies = (*(p for p in POLICIES if not p.policy_id.startswith("POL-KYC-REFRESH-")), newer)

    draft = _draft(facts, sources=CaseSources(policies))

    assert "POL-KYC-REFRESH-2027" in draft.follow_ups[0].question


# ---------- Assumptions and limits, POL-ALERT-2026 section 8 ----------
def _assumptions(draft):
    (line,) = [line for line in draft.narrative.splitlines() if line.startswith("Assumptions and limits. ")]
    return line


@pytest.mark.parametrize(
    ("stop", "said"),
    [
        pytest.param("other_bank", "The path stops at X, whose account is at another bank.", id="other-bank"),
        pytest.param("returned_to_customer", "Tracing stops where the funds return to X", id="returned"),
        pytest.param("no_qualifying_transfer", "no onward transfer met the tracing rule", id="nothing-qualifies"),
        pytest.param("loop", "Tracing stops at X, where the path loops", id="loop"),
        pytest.param("incomplete", "was not fully traced and may continue past X", id="incomplete"),
    ],
)
def test_note_says_where_the_path_stops_and_why(stop, said):
    from tests.unit.policy._facts import flow

    assert said in _assumptions(_draft(case(flow=flow("CUST", "X", stop_reason=stop))))


@pytest.mark.parametrize("facts", [pytest.param(case(), id="closure"), pytest.param(outage(), id="escalation")])
def test_note_built_by_code_states_the_limits_and_that_assumptions_were_not_assessed(facts):
    line = _assumptions(_draft(facts))

    assert (
        "activity at other banks is not visible" in line,
        "assumptions behind the recommendation were not assessed" in line,
    ) == (True, True)


def test_note_holds_the_writers_assumptions_after_the_limits():
    from tests.unit.agents._writing import prose_for_outage

    prose = prose_for_outage()

    assert _assumptions(_draft(outage(), prose=prose)).endswith(prose.assumptions)


@pytest.mark.parametrize(
    ("days", "said"),
    [
        pytest.param(["2026-02-10"], "dated 2026-02-10, so", id="one-date"),
        pytest.param(["2026-03-01", "2026-02-10"], "dated between 2026-02-10 and 2026-03-01, so", id="two-dates"),
    ],
)
def test_note_dates_the_registry_records(days, said):
    dates = [{**source(f"REG-{i}"), "as_of": day} for i, day in enumerate(days)]

    assert said in _assumptions(_draft(case(as_of_dates=dates)))


def test_note_has_no_registry_limit_without_a_registry_date():
    line = _assumptions(_draft(case(as_of_dates=[{**source("KYC", "kyc"), "as_of": "2026-01-16"}])))

    assert "registry records" not in line


@pytest.mark.parametrize(("path", "stated"), [(("CUST", "X"), False), (("CUST", "X", "Y"), True)])
def test_note_states_the_tracing_window_when_it_was_used(path, stated):
    assert ("The tracing window includes both" in _assumptions(_draft(case(path=path)))) is stated


def test_note_withholds_a_prohibited_assumption():
    from tests.unit.agents._writing import prose_for_outage

    claim = "This assumes a SAR will be filed."

    draft = _draft(outage(), prose=prose_for_outage().model_copy(update={"assumptions": claim}))

    assert claim not in draft.narrative


def test_opening_names_an_article_with_an_unclear_offence():
    facts = case()
    flag = Flag(code="article_offence_unclear", subject_id="MED-1")
    facts = facts.model_copy(update={"screening": facts.screening.model_copy(update={"flags": (flag,)})})

    draft = _draft(facts)

    assert (
        draft.reasons,
        "article MED-1 accuses the subject, but not clearly" in draft.narrative.splitlines()[0],
        "It is not a finding." in draft.narrative.splitlines()[0],
    ) == (("adverse_media",), True, True)
