"""Bank and model clients that write one trace entry per call (plan §9.3).

`app.py` wraps each client once and gives the wrapped ones to every agent, so no call can go untraced.
"""

import datetime as dt
from collections.abc import Awaitable, Callable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar

from pydantic import BaseModel, JsonValue

from aml_agent.contracts import (
    Account,
    AccountLedger,
    AlertDetail,
    AlertQueue,
    Article,
    CallContext,
    Company,
    Document,
    Draft,
    EntityAccounts,
    EntitySearch,
    Health,
    KycProfile,
    MediaSearch,
    ModelCall,
    ModelOutput,
    ModelResult,
    Person,
    Policy,
    PolicyList,
    Relationships,
    Review,
    ReviewReceipt,
    ScreeningSearch,
    TraceEntry,
    Transaction,
)
from aml_agent.observability.cost import Price, cost_usd
from aml_agent.pipeline.masking import sent_blocks
from aml_agent.ports import BankGateway, Clock, ModelClient, TraceSink
from aml_agent.resilience.retry import requests_sent

OUTSIDE_STEP = "none"
_step: ContextVar[str] = ContextVar("step", default=OUTSIDE_STEP)


@contextmanager
def tracing_step(step: str) -> Iterator[None]:
    """Name the step of every bank call made inside. Steps that run side by side each keep their own."""
    token = _step.set(step)
    try:
        yield
    finally:
        _step.reset(token)


class _Timer:
    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self.started_at: dt.datetime = clock.now()
        self._start = clock.monotonic()

    @property
    def ms(self) -> int:
        return round((self._clock.monotonic() - self._start) * 1000)


class TracingBankGateway:
    """A `BankGateway` that traces each request with the alert, the step and the agent that asked."""

    def __init__(self, bank: BankGateway, trace: TraceSink, clock: Clock) -> None:
        self._bank, self._trace, self._clock = bank, trace, clock

    async def _call[T: BaseModel](
        self, ctx: CallContext, method: str, request: Callable[[], Awaitable[T]], *about: object
    ) -> T:
        timer = _Timer(self._clock)
        sent = requests_sent.set(0)
        output: JsonValue = None
        error: str | None = None
        try:
            answer = await request()
            output = answer.model_dump(mode="json")
            return answer
        except BaseException as failure:
            error = type(failure).__name__
            raise
        finally:
            retries = max(0, requests_sent.get() - 1)
            requests_sent.reset(sent)
            self._trace.write(
                TraceEntry(
                    alert_id=ctx.alert_id,
                    step=_step.get(),
                    agent=ctx.component,
                    input_source=" ".join((method, *(str(item) for item in about if item is not None))),
                    output=output,
                    started_at=timer.started_at,
                    duration_ms=timer.ms,
                    retries=retries,
                    error=error,
                )
            )

    async def list_alerts(self, ctx: CallContext) -> AlertQueue:
        return await self._call(ctx, "list_alerts", lambda: self._bank.list_alerts(ctx))

    async def get_alert(self, ctx: CallContext, alert_id: str) -> AlertDetail:
        return await self._call(ctx, "get_alert", lambda: self._bank.get_alert(ctx, alert_id), alert_id)

    async def get_document(self, ctx: CallContext, alert_id: str, doc_id: str) -> Document:
        return await self._call(ctx, "get_document", lambda: self._bank.get_document(ctx, alert_id, doc_id), doc_id)

    async def get_transaction(self, ctx: CallContext, tx_id: str) -> Transaction:
        return await self._call(ctx, "get_transaction", lambda: self._bank.get_transaction(ctx, tx_id), tx_id)

    async def get_account(self, ctx: CallContext, account_id: str) -> Account:
        return await self._call(ctx, "get_account", lambda: self._bank.get_account(ctx, account_id), account_id)

    async def list_account_transactions(
        self, ctx: CallContext, account_id: str, date_from: dt.date, date_to: dt.date
    ) -> AccountLedger:
        return await self._call(
            ctx,
            "list_account_transactions",
            lambda: self._bank.list_account_transactions(ctx, account_id, date_from, date_to),
            account_id,
            date_from,
            date_to,
        )

    async def get_entity(self, ctx: CallContext, entity_id: str) -> Company | Person:
        return await self._call(ctx, "get_entity", lambda: self._bank.get_entity(ctx, entity_id), entity_id)

    async def get_relationships(self, ctx: CallContext, entity_id: str) -> Relationships:
        return await self._call(
            ctx, "get_relationships", lambda: self._bank.get_relationships(ctx, entity_id), entity_id
        )

    async def list_entity_accounts(self, ctx: CallContext, entity_id: str) -> EntityAccounts:
        return await self._call(
            ctx, "list_entity_accounts", lambda: self._bank.list_entity_accounts(ctx, entity_id), entity_id
        )

    async def search_entities(
        self, ctx: CallContext, name: str | None = None, address: str | None = None
    ) -> EntitySearch:
        return await self._call(
            ctx, "search_entities", lambda: self._bank.search_entities(ctx, name, address), name, address
        )

    async def get_kyc(self, ctx: CallContext, customer_id: str) -> KycProfile:
        return await self._call(ctx, "get_kyc", lambda: self._bank.get_kyc(ctx, customer_id), customer_id)

    async def search_screening(self, ctx: CallContext, name: str) -> ScreeningSearch:
        return await self._call(ctx, "search_screening", lambda: self._bank.search_screening(ctx, name), name)

    async def search_media(self, ctx: CallContext, query: str) -> MediaSearch:
        return await self._call(ctx, "search_media", lambda: self._bank.search_media(ctx, query), query)

    async def get_article(self, ctx: CallContext, article_id: str) -> Article:
        return await self._call(ctx, "get_article", lambda: self._bank.get_article(ctx, article_id), article_id)

    async def list_policies(self, ctx: CallContext) -> PolicyList:
        return await self._call(ctx, "list_policies", lambda: self._bank.list_policies(ctx))

    async def get_policy(self, ctx: CallContext, policy_id: str) -> Policy:
        return await self._call(ctx, "get_policy", lambda: self._bank.get_policy(ctx, policy_id), policy_id)

    async def post_review(self, ctx: CallContext, alert_id: str, draft: Draft) -> ReviewReceipt:
        return await self._call(ctx, "post_review", lambda: self._bank.post_review(ctx, alert_id, draft), alert_id)

    async def get_review(self, ctx: CallContext, review_id: str) -> Review:
        return await self._call(ctx, "get_review", lambda: self._bank.get_review(ctx, review_id), review_id)

    async def health(self, ctx: CallContext) -> Health:
        return await self._call(ctx, "health", lambda: self._bank.health(ctx))


class TracingModelClient:
    """A `ModelClient` that traces each call. `primary` is the platform asked first, `prices` is by platform.

    A replayed answer has the cost of the call that was recorded. A failed call has none, because its tokens are lost.
    The answer is traced with the real names. `sent` is what the mask inside this client let out.
    """

    def __init__(
        self,
        model: ModelClient,
        trace: TraceSink,
        clock: Clock,
        *,
        primary: str,
        prices: Mapping[str, Price] | None = None,
    ) -> None:
        self._model, self._trace, self._clock, self._primary = model, trace, clock, primary
        self._prices = prices or {}

    async def complete[OutputT: ModelOutput](self, call: ModelCall[OutputT]) -> ModelResult[OutputT]:
        timer = _Timer(self._clock)
        result: ModelResult[OutputT] | None = None
        error: str | None = None
        outer = sent_blocks.set(None)
        try:
            result = await self._model.complete(call)
            return result
        except BaseException as failure:
            error = type(failure).__name__
            raise
        finally:
            sent = sent_blocks.get()
            sent_blocks.reset(outer)
            price = None if result is None else self._prices.get(result.provider)
            self._trace.write(
                TraceEntry(
                    alert_id=call.context.alert_id,
                    step=call.context.step,
                    agent=call.context.agent,
                    input_source=" ".join(dict.fromkeys(block.content.source_id for block in call.data)),
                    output=None if result is None else result.parsed.model_dump(mode="json"),
                    started_at=timer.started_at,
                    duration_ms=timer.ms,
                    retries=0 if result is None else result.tries - 1,
                    error=error,
                    usage=None if result is None else result.usage,
                    cost_usd=None if result is None or price is None else cost_usd(result.usage, price),
                    provider=None if result is None else result.provider,
                    model=None if result is None else result.model,
                    prompt_id=call.prompt.prompt_id,
                    prompt_version=call.prompt.version,
                    prompt_hash=call.prompt.prompt_hash,
                    fallback=None if result is None else result.provider != self._primary,
                    replayed=None if result is None else result.replayed,
                    sent=sent,
                )
            )
