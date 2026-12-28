"""The HTTP bank gateway (docs/contracts.md section 5.2). Every request is answered in memory, so nothing is sent."""

import asyncio
import datetime as dt
import inspect
import json

import httpx
import pytest

from aml_agent.adapters.bank.http import HttpBankGateway, open_bank_gateway
from aml_agent.adapters.fakes import FakeClock
from aml_agent.contracts import (
    BadRequest,
    CallContext,
    Forbidden,
    GuardrailViolation,
    NotFound,
    PostUnconfirmed,
    RecordInvalid,
    ScreeningNotSent,
    ScreeningTimeout,
    ServiceUnavailable,
)
from aml_agent.ports import BankGateway
from aml_agent.resilience.breaker import BreakerState
from tests.contract.suites.samples import draft

CTX = CallContext(alert_id="ALR-W001", component="flow")
TX = {"tx_id": "TX-1", "date": "2026-06-01", "from_account": "A", "to_account": "B", "amount_usd": 10}
ALERT = {
    "alert_id": "ALR-W001",
    "customer_id": "ENT-1",
    "account_id": "NMB-1",
    "rule_id": "RM-07",
    "alert_date": "2026-06-04",
    "review_date": "2026-06-10",
    "triggered_transactions": ["TX-1"],
    "documents": ["DOC-1"],
}
SEARCH = {"search_id": "scr_1", "list_version": "L1", "threshold": 0.82, "hits": []}
RECEIPT = {"review_id": "rev_1", "status": "pending", "draft_hash": "abc"}
TIMED_OUT = httpx.Response(503, json={"error": "upstream_timeout", "retryable": True})

type Reply = httpx.Response | Exception


class Service:
    """Answers `replies` in turn, then the last one for ever. `/health` answers its own replies, then ok."""

    def __init__(self) -> None:
        self.replies: list[Reply] = []
        self.requests: list[httpx.Request] = []
        self.by_path: dict[str, Reply] = {}
        self.health: list[Reply] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            reply = self.health.pop(0) if self.health else httpx.Response(200, json={"status": "ok"})
        else:
            self.requests.append(request)
            reply = self.by_path.get(request.url.path) or (
                self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
            )
        if isinstance(reply, Exception):
            raise reply
        return httpx.Response(reply.status_code, headers=reply.headers, content=reply.content)


@pytest.fixture
def service():
    return Service()


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
async def gateway(service, clock):
    transport = httpx.MockTransport(service)
    async with open_bank_gateway(
        "http://bank.test", clock=clock, breaker_failures=5, probe_seconds=30, transport=transport
    ) as gateway:
        yield gateway


def _state(gateway: HttpBankGateway, name: str) -> BreakerState:
    return next(breaker.state for breaker in gateway.breakers if breaker.name == name)


# ---------- the shape ----------
def test_gateway_has_exactly_the_methods_of_the_interface():
    def methods(cls: type) -> set[str]:
        return {name for name, _ in inspect.getmembers(cls, inspect.isfunction) if not name.startswith("_")}

    assert methods(HttpBankGateway) == methods(BankGateway)


# ---------- headers and encoding ----------
async def test_request_carries_the_alert_and_the_component(gateway, service):
    service.replies = [httpx.Response(200, json=TX)]

    await gateway.get_transaction(CTX, "TX-1")

    headers = service.requests[0].headers
    assert (headers["X-Alert-Id"], headers["X-Client"]) == ("ALR-W001", "flow")


async def test_request_outside_an_alert_sends_none(gateway, service):
    service.replies = [httpx.Response(200, json={"alerts": []})]

    await gateway.list_alerts(CallContext.outside_alert("poller"))

    assert service.requests[0].headers["X-Alert-Id"] == "none"


async def test_get_document_reads_a_document_named_in_the_alert_manifest(gateway, service):
    service.replies = [
        httpx.Response(200, json=ALERT),
        httpx.Response(200, json={"doc_id": "DOC-1", "text": "Supplier invoice body."}),
    ]
    await gateway.get_alert(CTX, "ALR-W001")

    doc = await gateway.get_document(CTX, "ALR-W001", "DOC-1")

    assert (doc.doc_id, doc.text.text) == ("DOC-1", "Supplier invoice body.")


async def test_get_relationships_loads_entity_relationships(gateway, service):
    service.replies = [
        httpx.Response(
            200,
            json={"entity_id": "ENT-1", "registry_as_of": "2026-06-01", "owners": [], "directors": [], "owns": []},
        )
    ]

    rel = await gateway.get_relationships(CTX, "ENT-1")

    assert rel.entity_id == "ENT-1"


async def test_get_kyc_loads_customer_profile(gateway, service):
    service.replies = [
        httpx.Response(
            200,
            json={
                "customer_id": "ENT-1",
                "legal_name": "Northmarsh Co",
                "kyc_as_of": "2026-06-01",
                "declared_owners": [],
                "declared_directors": [],
                "declared_related_parties": [],
                "expected_activity": "Supplier invoices",
            },
        )
    ]

    kyc = await gateway.get_kyc(CTX, "ENT-1")

    assert kyc.customer_id == "ENT-1"


async def test_get_article_loads_a_news_article(gateway, service):
    service.replies = [
        httpx.Response(
            200,
            json={"article_id": "MED-1", "published": "2026-05-01", "headline": "Court update", "text": "Body text."},
        )
    ]

    article = await gateway.get_article(CTX, "MED-1")

    assert article.article_id == "MED-1"


async def test_get_policy_loads_policy_text(gateway, service):
    service.replies = [
        httpx.Response(200, json={"policy_id": "POL-ALERT-2026", "text": "Effective 2026-07-01.\nRules."})
    ]

    policy = await gateway.get_policy(CTX, "POL-ALERT-2026")

    assert policy.policy_id == "POL-ALERT-2026"


async def test_get_review_loads_a_queued_review(gateway, service):
    service.replies = [
        httpx.Response(
            200,
            json={
                "review_id": "rev_1",
                "alert_id": "ALR-W001",
                "status": "pending",
                "draft_hash": "abc",
                "draft": json.dumps(draft("ALR-W001").model_dump(mode="json")),
                "created_at": "2026-06-10T00:00:00Z",
            },
        )
    ]

    review = await gateway.get_review(CTX, "rev_1")

    assert review.review_id == "rev_1"


@pytest.mark.parametrize("name", ["Smith & Co", "Lot #4 Ltd", "A+B Trading"])
async def test_search_media_sends_special_characters_encoded(gateway, service, name):
    service.replies = [httpx.Response(200, json={"results": []})]

    await gateway.search_media(CTX, name)

    assert dict(service.requests[0].url.params) == {"q": name}


async def test_request_an_id_with_a_slash_stays_in_its_own_path_segment(gateway, service):
    service.replies = [httpx.Response(404, json={})]

    with pytest.raises(NotFound):
        await gateway.get_transaction(CTX, "../alerts")

    assert service.requests[0].url.raw_path == b"/v1/transactions/..%2Falerts"


# ---------- guards ----------
async def test_get_document_outside_the_manifest_sends_nothing(gateway, service):
    service.replies = [httpx.Response(200, json=ALERT)]
    await gateway.get_alert(CTX, "ALR-W001")

    with pytest.raises(GuardrailViolation):
        await gateway.get_document(CTX, "ALR-W001", "DOC-2")

    assert len(service.requests) == 1


async def test_ledger_of_an_outside_account_is_never_requested(gateway, service):
    service.replies = [httpx.Response(200, json={"account_id": "EXT-1", "holder_id": "ENT-1", "in_bank": False})]

    with pytest.raises(GuardrailViolation):
        await gateway.list_account_transactions(CTX, "EXT-1", dt.date(2026, 6, 1), dt.date(2026, 6, 3))

    assert [request.url.path for request in service.requests] == ["/v1/accounts/EXT-1"]


# ---------- the ledger window ----------
@pytest.fixture
def ledger(service):
    service.by_path["/v1/accounts/NMB-1"] = httpx.Response(
        200, json={"account_id": "NMB-1", "holder_id": "ENT-1", "in_bank": True}
    )

    def serve(*rows: dict[str, object]) -> None:
        service.by_path["/v1/accounts/NMB-1/transactions"] = httpx.Response(200, json={"transactions": list(rows)})

    return serve


async def _read_ledger(gateway: HttpBankGateway):
    return await gateway.list_account_transactions(CTX, "NMB-1", dt.date(2026, 6, 1), dt.date(2026, 6, 3))


async def test_ledger_asks_for_one_day_more_on_each_side(gateway, service, ledger):
    ledger()

    await _read_ledger(gateway)

    assert dict(service.requests[-1].url.params) == {"from": "2026-05-31", "to": "2026-06-04"}


async def test_ledger_leaves_out_the_extra_days(gateway, ledger):
    ledger({**TX, "tx_id": "TX-0", "date": "2026-05-31"}, TX, {**TX, "tx_id": "TX-9", "date": "2026-06-04"})

    transactions = (await _read_ledger(gateway)).transactions

    assert [tx.tx_id for tx in transactions] == ["TX-1"]


async def test_ledger_counts_a_repeated_transaction_once(gateway, ledger):
    ledger(TX, TX)

    transactions = (await _read_ledger(gateway)).transactions

    assert len(transactions) == 1


def _damaged(date: str) -> dict[str, object]:
    return {"tx_id": "TX-BAD", "date": date}


@pytest.mark.parametrize("date", ["2026-05-31", "2026-06-04", "2026-06-04T09:30:00"])
async def test_ledger_damaged_record_outside_the_range_is_not_reported(gateway, ledger, date):
    ledger(TX, _damaged(date))

    assert (await _read_ledger(gateway)).invalid == ()


@pytest.mark.parametrize("date", ["2026-06-01", "2026-06-03T18:30:00", "not a date", None])
async def test_ledger_damaged_record_that_may_be_inside_the_range_is_reported(gateway, ledger, date):
    ledger(TX, _damaged(date))

    assert [record.record_id for record in (await _read_ledger(gateway)).invalid] == ["TX-BAD"]


# ---------- retries on reads ----------
@pytest.mark.parametrize(
    "reply",
    [
        pytest.param(httpx.Response(500, json={}), id="5xx"),
        pytest.param(httpx.ReadTimeout("slow"), id="timeout"),
        pytest.param(httpx.RemoteProtocolError("dropped"), id="dropped-connection"),
        pytest.param(httpx.Response(200, content=b'{"tx_id": "TX'), id="bad-json"),
        pytest.param(httpx.Response(200, json=["not an object"]), id="not-an-object"),
    ],
)
async def test_read_that_keeps_failing_is_tried_four_times(gateway, service, reply):
    service.replies = [reply]

    with pytest.raises(ServiceUnavailable):
        await gateway.get_transaction(CTX, "TX-1")

    assert len(service.requests) == 4


async def test_read_answered_on_the_second_try_returns_the_record(gateway, service):
    service.replies = [httpx.Response(500, json={}), httpx.Response(200, json=TX)]

    assert (await gateway.get_transaction(CTX, "TX-1")).tx_id == "TX-1"


@pytest.mark.parametrize(("status", "error"), [(404, NotFound), (403, Forbidden), (400, BadRequest)])
async def test_read_refused_by_the_service_is_not_retried(gateway, service, status, error):
    service.replies = [httpx.Response(status, json={"error": "x"})]

    with pytest.raises(error):
        await gateway.get_transaction(CTX, "TX-1")

    assert len(service.requests) == 1


@pytest.mark.parametrize(
    ("stated", "seconds"),
    [
        pytest.param("7", 7, id="seconds"),
        pytest.param("Thu, 01 Jan 2026 00:00:09 GMT", 9, id="date"),
        pytest.param("Thu, 01 Jan 2026 00:00:09", 9, id="date-without-zone"),
    ],
)
async def test_rate_limit_is_retried_after_the_wait_the_service_states(gateway, service, clock, stated, seconds):
    service.replies = [httpx.Response(429, headers={"Retry-After": stated}), httpx.Response(200, json=TX)]

    await gateway.get_transaction(CTX, "TX-1")

    assert clock.sleeps == [seconds]


async def test_rate_limit_wait_over_cap_fails_without_sleeping(gateway, service, clock):
    service.replies = [httpx.Response(429, headers={"Retry-After": "86400"})]

    with pytest.raises(ServiceUnavailable):
        await gateway.get_transaction(CTX, "TX-1")

    assert clock.sleeps == []


# ---------- the bank breaker ----------
async def test_read_during_an_outage_waits_and_then_completes(gateway, service):
    service.replies = [*[httpx.Response(500, json={})] * 5, httpx.Response(200, json=TX)]
    with pytest.raises(ServiceUnavailable):
        await gateway.get_transaction(CTX, "TX-1")

    transaction = await gateway.get_transaction(CTX, "TX-1")

    assert transaction.tx_id == "TX-1"


# ---------- Unusable or partial service responses ----------
@pytest.mark.parametrize("record_id", ["", ".", ".."], ids=["empty", "current-directory", "parent-directory"])
async def test_get_entity_rejects_invalid_path_segments(gateway, record_id):
    with pytest.raises(BadRequest, match="ID"):
        await gateway.get_entity(CTX, record_id)


async def test_ledger_missing_transactions_is_not_an_empty_ledger(gateway, ledger, service):
    service.by_path["/v1/accounts/NMB-1/transactions"] = httpx.Response(200, json={})

    with pytest.raises(RecordInvalid):
        await _read_ledger(gateway)


async def test_entity_accounts_preserve_provenance_when_one_row_is_invalid(gateway, service):
    rows = [{"account_id": "A", "in_bank": True}, {"account_id": "B", "in_bank": "unknown"}]
    service.replies = [httpx.Response(200, json={"accounts": rows})]

    result = await gateway.list_entity_accounts(CTX, "ENT-1")

    assert (result.entity_id, result.accounts[0].account_id, result.invalid[0].record_id) == ("ENT-1", "A", "B")


async def test_entity_search_preserves_partial_results_and_truncation(gateway, service):
    rows = [{"type": "person", "entity_id": "P", "name": "Jo Reed"}, {"type": "unrecognised", "entity_id": "X"}]
    service.replies = [httpx.Response(200, json={"results": rows, "truncated": True})]

    result = await gateway.search_entities(CTX, name="Reed")

    assert (result.results[0].entity_id, result.invalid[0].record_id, result.truncated) == ("P", "X", True)


async def test_entity_search_encodes_just_the_supplied_parameters(gateway, service):
    service.replies = [httpx.Response(200, json={"results": []})]

    await gateway.search_entities(CTX, address="7 North & West")

    assert dict(service.requests[0].url.params) == {"address": "7 North & West"}


async def test_entity_search_rejects_non_list_results(gateway, service):
    service.replies = [httpx.Response(200, json={"results": {}})]

    with pytest.raises(RecordInvalid):
        await gateway.search_entities(CTX, name="Reed")


@pytest.mark.parametrize("bad", [{"threshold": "unknown"}, {"list_version": None}], ids=["threshold", "list-version"])
async def test_screening_rejects_incomplete_search_evidence(gateway, service, bad):
    service.replies = [httpx.Response(200, json={**SEARCH, **bad})]

    with pytest.raises(RecordInvalid):
        await gateway.search_screening(CTX, "Corran Mills")


async def test_screening_server_error_without_timeout_is_unavailable(gateway, service):
    service.replies = [httpx.Response(500, json={"error": "offline"})]

    with pytest.raises(ServiceUnavailable):
        await gateway.search_screening(CTX, "Corran Mills")


async def test_unparseable_retry_after_falls_back_to_the_retry_policy(gateway, service):
    service.replies = [httpx.Response(429, headers={"Retry-After": "later"}), httpx.Response(200, json=TX)]

    result = await gateway.get_transaction(CTX, "TX-1")

    assert result.tx_id == "TX-1"


async def test_post_that_never_connected_reports_unavailability(gateway, service):
    service.replies = [httpx.ConnectError("not sent")]

    with pytest.raises(ServiceUnavailable):
        await gateway.post_review(CTX, "ALR-W001", draft())


async def test_bank_stops_after_three_recoveries_that_only_restore_health_checks(service, clock):
    # Health probes succeed, but the requested endpoint stays down.
    service.replies = [httpx.Response(500)]
    async with open_bank_gateway(
        "http://bank.test", clock=clock, breaker_failures=1, probe_seconds=30, transport=httpx.MockTransport(service)
    ) as bank:
        with pytest.raises(ServiceUnavailable):
            await bank.get_transaction(CTX, "TX-1")

    assert len(service.requests) == 4


async def test_read_during_an_outage_probes_until_health_answers(gateway, service, clock):
    service.health = [httpx.ConnectError("down"), httpx.Response(500, json={})]
    service.replies = [*[httpx.ConnectError("down")] * 4, httpx.Response(200, json=TX)]

    await gateway.get_transaction(CTX, "TX-1")

    assert clock.sleeps.count(30) == 2


async def test_two_records_that_always_fail_do_not_hold_the_queue_for_ever(gateway, service):
    service.replies = [httpx.RemoteProtocolError("dropped")]
    for _ in range(3):
        with pytest.raises(ServiceUnavailable):
            await gateway.get_transaction(CTX, "TX-1")

    assert _state(gateway, "bank") is BreakerState.CLOSED


@pytest.mark.parametrize("in_flight", [1, 2, 4])
async def test_outage_of_a_minute_pauses_every_read_and_fails_none(clock, in_flight):
    def service(request: httpx.Request) -> httpx.Response:
        if clock.monotonic() < 60:
            raise httpx.ConnectError("down")
        return httpx.Response(200, json={"status": "ok"} if request.url.path == "/health" else TX)

    async with open_bank_gateway(
        "http://bank.test",
        clock=clock,
        breaker_failures=5,
        probe_seconds=30,
        transport=httpx.MockTransport(service),
    ) as gateway:
        results = await asyncio.gather(*(gateway.get_transaction(CTX, "TX-1") for _ in range(in_flight)))

    assert len(results) == in_flight


# ---------- screening ----------
async def test_screening_upstream_timeout_is_raised_after_one_request(gateway, service):
    service.replies = [TIMED_OUT]

    with pytest.raises(ScreeningTimeout):
        await gateway.search_screening(CTX, "Corran Mills")

    assert len(service.requests) == 1


async def test_screening_upstream_timeout_never_opens_the_breaker(gateway, service):
    service.replies = [TIMED_OUT]

    for _ in range(6):
        with pytest.raises(ScreeningTimeout):
            await gateway.search_screening(CTX, "Corran Mills")

    assert _state(gateway, "screening") is BreakerState.CLOSED


async def test_screening_with_no_connection_was_not_sent(gateway, service):
    service.replies = [httpx.ConnectError("refused")]

    with pytest.raises(ScreeningNotSent):
        await gateway.search_screening(CTX, "Corran Mills")


async def test_screening_dropped_after_sending_is_not_reported_as_unsent(gateway, service):
    service.replies = [httpx.ReadTimeout("slow")]

    with pytest.raises(ServiceUnavailable):
        await gateway.search_screening(CTX, "Corran Mills")

    assert len(service.requests) == 1


async def test_screening_that_cannot_reach_the_service_five_times_opens_its_breaker(gateway, service):
    service.replies = [httpx.ConnectError("refused")]

    for _ in range(5):
        with pytest.raises(ScreeningNotSent):
            await gateway.search_screening(CTX, "Corran Mills")

    assert (_state(gateway, "screening"), _state(gateway, "bank")) == (BreakerState.OPEN, BreakerState.CLOSED)


async def test_screening_while_its_breaker_is_open_waits_then_searches(gateway, service):
    service.replies = [*[httpx.ConnectError("refused")] * 5, httpx.Response(200, json=SEARCH)]
    for _ in range(5):
        with pytest.raises(ScreeningNotSent):
            await gateway.search_screening(CTX, "Corran Mills")

    search = await gateway.search_screening(CTX, "Corran Mills")

    assert search.hits == ()


# ---------- posting ----------
async def test_post_review_sends_the_draft_with_its_alert(gateway, service):
    service.replies = [httpx.Response(201, json=RECEIPT)]

    await gateway.post_review(CTX, "ALR-W001", draft())

    assert json.loads(service.requests[0].content) == {
        "alert_id": "ALR-W001",
        "draft": draft().model_dump(mode="json"),
    }


@pytest.mark.parametrize(
    "reply",
    [
        pytest.param(httpx.ReadTimeout("slow"), id="timeout"),
        pytest.param(httpx.RemoteProtocolError("dropped"), id="dropped-connection"),
        pytest.param(httpx.Response(502, json={}), id="bad-gateway"),
        pytest.param(httpx.Response(504, json={}), id="gateway-timeout"),
        pytest.param(httpx.Response(201, content=b"{"), id="unreadable-receipt"),
        pytest.param(httpx.Response(201, json={"status": "pending"}), id="receipt-without-an-id"),
    ],
)
async def test_post_review_with_no_clear_answer_is_never_sent_again(gateway, service, reply):
    service.replies = [reply]

    with pytest.raises(PostUnconfirmed):
        await gateway.post_review(CTX, "ALR-W001", draft())

    assert len(service.requests) == 1


async def test_post_review_unanswered_as_the_breaker_opens_is_never_sent_again(gateway, service):
    service.replies = [*[httpx.Response(500, json={})] * 4, httpx.ReadTimeout("slow")]
    with pytest.raises(ServiceUnavailable):
        await gateway.get_transaction(CTX, "TX-1")

    with pytest.raises(PostUnconfirmed):
        await gateway.post_review(CTX, "ALR-W001", draft())

    assert len(service.requests) == 5


@pytest.mark.parametrize("reply", [httpx.ConnectError("refused"), httpx.Response(500, json={})])
async def test_post_review_that_was_not_queued_is_sent_again(gateway, service, reply):
    service.replies = [reply, httpx.Response(201, json=RECEIPT)]

    receipt = await gateway.post_review(CTX, "ALR-W001", draft())

    assert receipt.review_id == "rev_1"


# ---------- health ----------
async def test_health_is_tried_once(gateway, service, clock):
    service.health = [httpx.ConnectError("down")]

    with pytest.raises(ServiceUnavailable):
        await gateway.health(CTX)

    assert clock.sleeps == []


# ---------- what an error says ----------
async def test_error_message_holds_no_search_text(gateway, service):
    service.replies = [httpx.Response(500, json={})]

    with pytest.raises(ServiceUnavailable) as caught:
        await gateway.search_media(CTX, "Ilse Marrow")

    assert "Marrow" not in str(caught.value)


async def test_logs_hold_no_search_text(gateway, service, caplog):
    service.replies = [httpx.Response(200, json={"results": []})]
    caplog.set_level("INFO")

    await gateway.search_media(CTX, "Ilse Marrow")

    assert "Marrow" not in caplog.text


async def test_probe_answered_with_an_unexpected_status_still_closes_the_breaker(gateway, service):
    service.health = [httpx.Response(404, json={})]
    service.replies = [*[httpx.ConnectError("down")] * 5, httpx.Response(200, json=TX)]
    with pytest.raises(ServiceUnavailable):
        await gateway.get_transaction(CTX, "TX-1")

    transaction = await gateway.get_transaction(CTX, "TX-1")

    assert transaction.tx_id == "TX-1"
