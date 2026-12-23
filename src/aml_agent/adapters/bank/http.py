"""The bank service over HTTP: one method per endpoint of docs/API.md (docs/contracts.md section 5.2).

Every request goes through `_send`, which sets both headers and turns every httpx exception into one of ours. Reads and
posts share the bank breaker, and the screening search has its own (ADR 0003). An error message holds the path and the
status, never a query or a body, because those hold case text.
"""

import datetime as dt
import logging
import random as _random
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import quote

import httpx

from aml_agent.contracts import (
    Account,
    AccountLedger,
    AccountSummary,
    AlertDetail,
    AlertQueue,
    AlertSummary,
    Article,
    BadRequest,
    BankError,
    CallContext,
    Company,
    Document,
    Draft,
    Entity,
    EntityAccounts,
    EntitySearch,
    Forbidden,
    GuardrailViolation,
    Health,
    InvalidRecord,
    KycProfile,
    MediaHit,
    MediaSearch,
    NotFound,
    Person,
    Policy,
    PolicyList,
    PolicySummary,
    PostUnconfirmed,
    RecordInvalid,
    Relationships,
    Review,
    ReviewReceipt,
    ScreeningHit,
    ScreeningNotSent,
    ScreeningSearch,
    ScreeningTimeout,
    ServiceUnavailable,
    Transaction,
    load_entity,
    load_record,
    load_records,
)
from aml_agent.ports import BankGateway, Clock
from aml_agent.resilience.breaker import CircuitBreaker
from aml_agent.resilience.retry import BANK_POLICY, BreakerOpen, RequestFailed, call_with_retry

READ_SECONDS = 20
"""The service waits up to 15 seconds for its own database lock (docs/reliability-slo.md section 3)."""
POST_SECONDS = 60
PROBE_SECONDS = 5

MAX_RECOVERIES = 3
"""How often one call waits out an open breaker and starts its tries again. A record that always fails would otherwise
open the breaker again after each good probe, and hold the queue for ever."""

_DAY = dt.timedelta(days=1)
_MAY_BE_QUEUED = (httpx.codes.BAD_GATEWAY, httpx.codes.GATEWAY_TIMEOUT)
_NEVER_CONNECTED = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)

type Json = dict[str, Any]


def _segment(record_id: str) -> str:
    """An ID as one path segment, so it can't reach another endpoint."""
    if record_id in ("", ".", ".."):
        raise BadRequest("an ID is empty or is a path")
    return quote(record_id, safe="")


def _drop_outside(rows: object, date_from: dt.date, date_to: dt.date) -> object:
    """Leave out each ledger row whose date can be read and is outside the range, before any row is loaded.

    So a damaged record from the extra days is not reported. One whose date can't be read is kept, and is reported.
    """
    if not isinstance(rows, list):
        return rows

    def outside(row: object) -> bool:
        stated = row.get("date") if isinstance(row, dict) else None
        try:
            day = dt.date.fromisoformat(str(stated)[:10])
        except ValueError:
            return False
        return not date_from <= day <= date_to

    return [row for row in rows if not outside(row)]


def _stated_wait(response: httpx.Response, now: dt.datetime) -> float | None:
    """The seconds a Retry-After header asks for, given as a number or a date. None if it says neither."""
    stated = response.headers.get("Retry-After", "").strip()
    if stated.isdecimal():
        return float(stated)
    try:
        until = parsedate_to_datetime(stated)
    except ValueError:
        return None
    if until.tzinfo is None:
        until = until.replace(tzinfo=dt.UTC)
    return max(0.0, (until - now).total_seconds())


class _NotSent(RequestFailed):
    """The connection was never made, so the service can't have seen the request."""


class HttpBankGateway:
    """Sends the requests docs/API.md lists and no other. Build it with `open_bank_gateway`."""

    def __init__(
        self,
        client: httpx.AsyncClient,
        *,
        bank: CircuitBreaker,
        screening: CircuitBreaker,
        clock: Clock,
        random: Callable[[], float] = _random.random,
    ) -> None:
        self._client = client
        self._bank = bank
        self._screening = screening
        self._clock = clock
        self._random = random
        # Both are kept per alert: nothing one alert read is used for another (plan §3.4).
        self._manifests: dict[str, frozenset[str]] = {}
        self._in_bank: dict[tuple[str, str], bool] = {}

    @property
    def breakers(self) -> tuple[CircuitBreaker, ...]:
        """For the poller, which starts no alert while one is open, and for the operations page."""
        return (self._bank, self._screening)

    # ---------- alerts and documents ----------
    async def list_alerts(self, ctx: CallContext) -> AlertQueue:
        body = await self._read(ctx, "/v1/alerts")
        alerts, invalid = load_records(AlertSummary, body.get("alerts"))
        return AlertQueue(alerts=alerts, invalid=invalid)

    async def get_alert(self, ctx: CallContext, alert_id: str) -> AlertDetail:
        detail = load_record(AlertDetail, await self._read(ctx, f"/v1/alerts/{_segment(alert_id)}"))
        self._manifests[alert_id] = frozenset(detail.documents)
        return detail

    async def get_document(self, ctx: CallContext, alert_id: str, doc_id: str) -> Document:
        if doc_id not in self._manifests.get(alert_id, frozenset()):
            raise GuardrailViolation(f"{doc_id} is not in the manifest read for {alert_id}")
        path = f"/v1/alerts/{_segment(alert_id)}/documents/{_segment(doc_id)}"
        return load_record(Document, await self._read(ctx, path))

    # ---------- ledger ----------
    async def get_transaction(self, ctx: CallContext, tx_id: str) -> Transaction:
        return load_record(Transaction, await self._read(ctx, f"/v1/transactions/{_segment(tx_id)}"))

    async def get_account(self, ctx: CallContext, account_id: str) -> Account:
        account = load_record(Account, await self._read(ctx, f"/v1/accounts/{_segment(account_id)}"))
        self._in_bank[ctx.alert_id, account_id] = account.in_bank
        return account

    async def list_account_transactions(
        self, ctx: CallContext, account_id: str, date_from: dt.date, date_to: dt.date
    ) -> AccountLedger:
        if (ctx.alert_id, account_id) not in self._in_bank:
            await self.get_account(ctx, account_id)
        if not self._in_bank[ctx.alert_id, account_id]:
            raise GuardrailViolation(f"{account_id} is outside the bank, so it has no ledger to read")
        # The service compares dates as text, so a timestamp on the last day would drop out (plan §1.2).
        window = {"from": (date_from - _DAY).isoformat(), "to": (date_to + _DAY).isoformat()}
        body = await self._read(ctx, f"/v1/accounts/{_segment(account_id)}/transactions", window)
        rows, invalid = load_records(Transaction, _drop_outside(body.get("transactions"), date_from, date_to))
        by_id: dict[str, Transaction] = {}
        for row in rows:
            by_id.setdefault(row.tx_id, row)
        return AccountLedger(account_id=account_id, transactions=tuple(by_id.values()), invalid=invalid)

    # ---------- registry and KYC ----------
    async def get_entity(self, ctx: CallContext, entity_id: str) -> Company | Person:
        return load_entity(await self._read(ctx, f"/v1/entities/{_segment(entity_id)}"))

    async def get_relationships(self, ctx: CallContext, entity_id: str) -> Relationships:
        return load_record(Relationships, await self._read(ctx, f"/v1/entities/{_segment(entity_id)}/relationships"))

    async def list_entity_accounts(self, ctx: CallContext, entity_id: str) -> EntityAccounts:
        body = await self._read(ctx, f"/v1/entities/{_segment(entity_id)}/accounts")
        accounts, invalid = load_records(AccountSummary, body.get("accounts"))
        return EntityAccounts(entity_id=entity_id, accounts=accounts, invalid=invalid)

    async def search_entities(
        self, ctx: CallContext, name: str | None = None, address: str | None = None
    ) -> EntitySearch:
        query = {key: value for key, value in (("name", name), ("address", address)) if value is not None}
        body = await self._read(ctx, "/v1/entities", query)
        rows = body.get("results")
        if not isinstance(rows, list):
            raise RecordInvalid("EntitySearch", None, ("results",))
        results: list[Entity] = []
        invalid: list[InvalidRecord] = []
        for row in rows:
            try:
                results.append(load_entity(row))
            except RecordInvalid as error:
                invalid.append(
                    InvalidRecord(record_type=error.record_type, record_id=error.record_id, fields=error.fields)
                )
        return EntitySearch(results=tuple(results), truncated=body.get("truncated") is True, invalid=tuple(invalid))

    async def get_kyc(self, ctx: CallContext, customer_id: str) -> KycProfile:
        return load_record(KycProfile, await self._read(ctx, f"/v1/kyc/{_segment(customer_id)}"))

    # ---------- screening and news ----------
    async def search_screening(self, ctx: CallContext, name: str) -> ScreeningSearch:
        path = "/v1/screening/search"
        await self._screening.wait_until_closed()
        try:
            response = await self._send(ctx, "POST", path, json={"name": name})
        except _NotSent as failure:
            self._screening.record_failure()
            raise ScreeningNotSent(str(failure)) from failure
        except RequestFailed as failure:
            self._screening.record_failure()
            raise ServiceUnavailable(str(failure)) from failure
        # Any answer at all shows that the service can be reached, so no status counts toward this breaker (ADR 0003).
        self._screening.record_success()
        try:
            body = self._body(response, path)
        except RequestFailed as failure:
            if _is_upstream_timeout(response):
                raise ScreeningTimeout(str(failure)) from failure
            raise ServiceUnavailable(str(failure)) from failure
        hits, invalid = load_records(ScreeningHit, body.get("hits"))
        missing = tuple(key for key in ("list_version", "search_id") if not isinstance(body.get(key), str))
        threshold = body.get("threshold")
        if missing or not isinstance(threshold, int | float):
            raise RecordInvalid("ScreeningSearch", None, missing or ("threshold",))
        return ScreeningSearch(
            search_id=body["search_id"],
            searched_name=name,
            list_version=body["list_version"],
            threshold=threshold,
            hits=hits,
            invalid=invalid,
        )

    async def search_media(self, ctx: CallContext, query: str) -> MediaSearch:
        body = await self._read(ctx, "/v1/media/search", {"q": query})
        results, invalid = load_records(MediaHit, body.get("results"))
        return MediaSearch(query=query, results=results, invalid=invalid)

    async def get_article(self, ctx: CallContext, article_id: str) -> Article:
        return load_record(Article, await self._read(ctx, f"/v1/media/{_segment(article_id)}"))

    # ---------- policies ----------
    async def list_policies(self, ctx: CallContext) -> PolicyList:
        body = await self._read(ctx, "/v1/policies")
        policies, invalid = load_records(PolicySummary, body.get("policies"))
        return PolicyList(policies=policies, invalid=invalid)

    async def get_policy(self, ctx: CallContext, policy_id: str) -> Policy:
        return load_record(Policy, await self._read(ctx, f"/v1/policies/{_segment(policy_id)}"))

    # ---------- review queue ----------
    async def post_review(self, ctx: CallContext, alert_id: str, draft: Draft) -> ReviewReceipt:
        path = "/v1/reviews"
        payload = {"alert_id": alert_id, "draft": draft.model_dump(mode="json")}

        async def post() -> Json:
            try:
                response = await self._send(ctx, "POST", path, json=payload, seconds=POST_SECONDS)
            except _NotSent:
                raise
            except RequestFailed as failure:
                raise RequestFailed(str(failure), retry=False) from failure
            try:
                return self._body(response, path)
            except RequestFailed as failure:
                # A receipt we can't read means that the review was queued. A proxy can send a 502 or 504 after it was.
                raise RequestFailed(
                    str(failure),
                    retry_after=failure.retry_after,
                    counts=failure.counts,
                    retry=not response.is_success and response.status_code not in _MAY_BE_QUEUED,
                ) from failure

        try:
            return load_record(ReviewReceipt, await self._until_answered(post))
        except RequestFailed as failure:
            if failure.retry:
                raise ServiceUnavailable(str(failure)) from failure
            raise PostUnconfirmed(f"{alert_id}: {failure}") from failure
        except RecordInvalid as error:
            raise PostUnconfirmed(f"{alert_id}: {error}") from error

    async def get_review(self, ctx: CallContext, review_id: str) -> Review:
        return load_record(Review, await self._read(ctx, f"/v1/reviews/{_segment(review_id)}"))

    # ---------- health ----------
    async def health(self, ctx: CallContext) -> Health:
        try:
            response = await self._send(ctx, "GET", "/health", seconds=PROBE_SECONDS)
            return load_record(Health, self._body(response, "/health"))
        except RequestFailed as failure:
            raise ServiceUnavailable(str(failure)) from failure

    # ---------- sending ----------
    async def _read(self, ctx: CallContext, path: str, params: Mapping[str, str] | None = None) -> Json:
        async def get() -> Json:
            return self._body(await self._send(ctx, "GET", path, params=params), path)

        try:
            return await self._until_answered(get)
        except RequestFailed as failure:
            raise ServiceUnavailable(str(failure)) from failure

    async def _until_answered(self, request: Callable[[], Awaitable[Json]]) -> Json:
        """Send with retries. While the breaker is open, wait and then start again, up to `MAX_RECOVERIES` times."""
        recoveries = 0
        while True:
            await self._bank.wait_until_closed()
            try:
                answer = await call_with_retry(
                    request, policy=BANK_POLICY, breaker=self._bank, clock=self._clock, random=self._random
                )
            except BreakerOpen as opened:
                if not isinstance(opened.__cause__, RequestFailed):
                    continue
                recoveries += 1
                if recoveries > MAX_RECOVERIES:
                    await self._bank.wait_until_closed()
                    raise opened.__cause__ from None
            else:
                return answer.value

    async def _send(
        self,
        ctx: CallContext,
        method: str,
        path: str,
        *,
        params: Mapping[str, str] | None = None,
        json: Json | None = None,
        seconds: float = READ_SECONDS,
    ) -> httpx.Response:
        """One request. Raises `RequestFailed` when no response came back."""
        headers = {"X-Alert-Id": ctx.alert_id, "X-Client": ctx.component}
        try:
            return await self._client.request(method, path, params=params, json=json, headers=headers, timeout=seconds)
        except _NEVER_CONNECTED as error:
            raise _NotSent(f"{method} {path}: {type(error).__name__}") from error
        except httpx.RequestError as error:
            raise RequestFailed(f"{method} {path}: {type(error).__name__}") from error

    def _body(self, response: httpx.Response, path: str) -> Json:
        """The JSON object of a good response. Any other response raises."""
        status = response.status_code
        what = f"{path}: HTTP {status}"
        if status == httpx.codes.NOT_FOUND:
            raise NotFound(what)
        if status == httpx.codes.FORBIDDEN:
            raise Forbidden(what)
        if status == httpx.codes.TOO_MANY_REQUESTS:
            raise RequestFailed(what, retry_after=_stated_wait(response, self._clock.now()), counts=False)
        if response.is_server_error:
            raise RequestFailed(what)
        if not response.is_success:
            raise BadRequest(what)
        body = _json_object(response)
        if body is None:
            raise RequestFailed(f"{what} with an unreadable body", counts=False)
        return body


def _json_object(response: httpx.Response) -> Json | None:
    try:
        body = response.json()
    except ValueError:
        return None
    return body if isinstance(body, dict) else None


def _is_upstream_timeout(response: httpx.Response) -> bool:
    body = _json_object(response)
    return response.status_code == httpx.codes.SERVICE_UNAVAILABLE and (body or {}).get("error") == "upstream_timeout"


@asynccontextmanager
async def open_bank_gateway(
    base_url: str,
    *,
    clock: Clock,
    breaker_failures: int,
    probe_seconds: float,
    transport: httpx.AsyncBaseTransport | None = None,
    traced: Callable[[BankGateway], BankGateway] = lambda gateway: gateway,
) -> AsyncIterator[HttpBankGateway]:
    """A gateway with its two breakers. Closes the connections and stops the probes at the end.

    `traced` wraps the gateway the probes go through, so the trace has them too.
    """
    # Both libraries log each URL, and a search holds a name.
    for library in ("httpx", "httpcore"):
        logging.getLogger(library).setLevel(logging.WARNING)
    # trust_env is off so that no proxy named in the environment ever sees case data.
    async with httpx.AsyncClient(base_url=base_url, transport=transport, trust_env=False) as client:

        async def probe() -> None:
            try:
                await traced(gateway).health(CallContext.outside_alert("breaker"))
            except ServiceUnavailable as error:
                raise RequestFailed(str(error)) from error
            except BankError:
                return  # It answered, so it can be reached.

        bank, screening = (
            CircuitBreaker(name, probe=probe, clock=clock, failures=breaker_failures, probe_seconds=probe_seconds)
            for name in ("bank", "screening")
        )
        gateway = HttpBankGateway(client, bank=bank, screening=screening, clock=clock)
        try:
            yield gateway
        finally:
            await bank.aclose()
            await screening.aclose()
