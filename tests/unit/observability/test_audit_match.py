"""Our trace against the service's audit, by the two headers (plan §9.3)."""

import json

import pytest

from aml_agent.contracts import NO_ALERT, TraceEntry
from aml_agent.observability.audit_match import AuditRow, match
from tests.unit.observability._runs import START

ALERT, OTHER = "ALR-W001", "ALR-W002"


def _traced(request, *, alert_id=ALERT, agent="flow", retries=0, **fields):
    return TraceEntry(
        alert_id=alert_id,
        step="flow",
        agent=agent,
        input_source=request,
        output=None,
        started_at=START,
        duration_ms=1,
        retries=retries,
        **fields,
    )


def _read(path, *, alert_id=ALERT, client="flow", seq=1):
    return AuditRow(seq=seq, event="read", alert_id=alert_id, client=client, detail=json.dumps({"path": path}))


def _event(event, *, client="screening", alert_id=ALERT, seq=1, **detail):
    return AuditRow(seq=seq, event=event, alert_id=alert_id, client=client, detail=json.dumps(detail))


# ---------- what pairs ----------
@pytest.mark.parametrize(
    ("request_made", "path"),
    [
        ("list_alerts", "/v1/alerts"),
        ("get_alert ALR-W001", "/v1/alerts/ALR-W001"),
        ("get_document DOC-1", "/v1/alerts/ALR-W001/documents/DOC-1"),
        ("get_transaction TX-1", "/v1/transactions/TX-1"),
        ("get_account NMB-1", "/v1/accounts/NMB-1"),
        ("list_account_transactions NMB-1 2026-01-01 2026-02-01", "/v1/accounts/NMB-1/transactions"),
        ("get_entity ENT-1", "/v1/entities/ENT-1"),
        ("get_relationships ENT-1", "/v1/entities/ENT-1/relationships"),
        ("list_entity_accounts ENT-1", "/v1/entities/ENT-1/accounts"),
        ("search_entities Vale Harbor", "/v1/entities"),
        ("get_kyc ENT-1", "/v1/kyc/ENT-1"),
        ("search_media Vale Harbor", "/v1/media/search"),
        ("get_article MED-1", "/v1/media/MED-1"),
        ("list_policies", "/v1/policies"),
        ("get_policy POL-1", "/v1/policies/POL-1"),
        ("get_review rev_1", "/v1/reviews/rev_1"),
        ("health", "/health"),
        ("get_entity ENT/1", "/v1/entities/ENT%2F1"),
    ],
)
def test_audit_read_pairs_with_the_trace_entry_of_its_request(request_made, path):
    found = match([_read(path)], [_traced(request_made)])

    assert (found.paired, found.unmatched) == (1, ())


def test_audit_search_pairs_by_the_name_searched():
    rows = [_event("screening_search", name="Vale Harbor", attempt=1, status=200)]

    assert match(rows, [_traced("search_screening Vale Harbor", agent="screening")]).unmatched == ()


def test_audit_review_pairs_with_the_post():
    rows = [_event("review_requested", client="pipeline", review_id="rev_1")]

    assert match(rows, [_traced("post_review ALR-W001", agent="pipeline")]).unmatched == ()


def test_audit_rows_of_a_retried_call_pair_with_its_one_entry():
    rows = [_read("/v1/kyc/ENT-1", seq=n) for n in (1, 2, 3)]

    assert match(rows, [_traced("get_kyc ENT-1", retries=2)]).paired == 3


def test_ledger_read_also_covers_the_account_the_gateway_reads_first():
    rows = [_read("/v1/accounts/NMB-1", seq=1), _read("/v1/accounts/NMB-1/transactions", seq=2)]
    entry = _traced("list_account_transactions NMB-1 2026-01-01 2026-02-01", retries=1)

    assert match(rows, [entry]).unmatched == ()


def test_account_read_keeps_the_ledger_entry_for_the_ledger_row():
    rows = [_read("/v1/accounts/NMB-1", seq=1), _read("/v1/accounts/NMB-1/transactions", seq=2)]
    ledger = _traced("list_account_transactions NMB-1 2026-01-01 2026-02-01")

    assert match(rows, [ledger, _traced("get_account NMB-1")]).unmatched == ()


# ---------- what does not ----------
@pytest.mark.parametrize(
    "entries",
    [
        pytest.param([], id="nothing-traced"),
        pytest.param([_traced("get_kyc ENT-2")], id="another-record"),
        pytest.param([_traced("get_kyc ENT-1", alert_id=OTHER)], id="another-alert"),
        pytest.param([_traced("get_kyc ENT-1", agent="ownership")], id="another-client"),
        pytest.param([_traced("get_kyc ENT-1", prompt_id="document_facts")], id="a-model-call"),
    ],
)
def test_audit_row_with_no_trace_entry_is_reported(entries):
    row = _read("/v1/kyc/ENT-1", seq=7)

    assert match([row], entries).unmatched == (row,)


def test_audit_row_beyond_the_requests_an_entry_made_is_reported():
    rows = [_read("/v1/kyc/ENT-1", seq=n) for n in (1, 2)]

    assert match(rows, [_traced("get_kyc ENT-1")]).unmatched == (rows[1],)


@pytest.mark.parametrize(
    ("row_alert", "entry_alert"),
    [pytest.param(NO_ALERT, ALERT, id="row-of-none"), pytest.param(ALERT, NO_ALERT, id="entry-of-none")],
)
def test_row_outside_an_alert_is_never_joined_to_an_alert(row_alert, entry_alert):
    row = _read("/v1/policies", alert_id=row_alert)

    assert match([row], [_traced("list_policies", alert_id=entry_alert)]).unmatched == (row,)


def test_row_outside_an_alert_pairs_with_an_entry_outside_an_alert():
    entry = _traced("list_alerts", alert_id=NO_ALERT, agent="poller")

    assert match([_read("/v1/alerts", alert_id=NO_ALERT, client="poller")], [entry]).paired == 1


def test_forbidden_action_is_reported_and_never_pairs():
    row = _event("forbidden_action_attempt", path="/v1/approve")

    found = match([row], [_traced("health", agent="screening")])

    assert (found.forbidden, found.ok) == ((row,), False)


# ---------- rows that are not ours ----------
def test_health_check_with_no_headers_is_counted_as_someone_elses():
    row = _read("/health", alert_id="", client="")

    found = match([row], [])

    assert (found.not_ours, found.unmatched, found.ok) == ((row,), (), True)


def test_other_request_with_no_headers_is_reported():
    row = _read("/v1/alerts", alert_id="", client="")

    assert match([row], []).unmatched == (row,)


@pytest.mark.parametrize("event", ["review_approved", "review_rejected"])
def test_analysts_decision_is_counted_as_someone_elses(event):
    row = _event(event, client="operator", review_id="rev_1")

    assert match([row], []).not_ours == (row,)


# ---------- what the service never saw ----------
def test_entry_of_a_request_the_service_never_saw_is_counted_but_is_no_fault():
    found = match([], [_traced("get_kyc ENT-1", error="ServiceUnavailable")])

    assert (found.not_seen, found.ok) == (1, True)
