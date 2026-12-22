"""The bank service, one typed method per endpoint of docs/API.md (docs/contracts.md section 5.2)."""

import datetime as dt
from typing import Protocol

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
    Person,
    Policy,
    PolicyList,
    Relationships,
    Review,
    ReviewReceipt,
    ScreeningSearch,
    Transaction,
)


class BankGateway(Protocol):
    """Every request to the bank service goes through here. No other method exists, so no other request can be sent.

    Each method sends `ctx` as `X-Alert-Id` and `X-Client`. It raises only `NotFound`, `Forbidden`, `BadRequest`,
    `ServiceUnavailable`, `ScreeningTimeout`, `ScreeningNotSent`, `PostUnconfirmed` and `RecordInvalid`.
    """

    async def list_alerts(self, ctx: CallContext) -> AlertQueue:
        """`GET /v1/alerts`: the queue."""
        ...

    async def get_alert(self, ctx: CallContext, alert_id: str) -> AlertDetail:
        """`GET /v1/alerts/{alert_id}`: narrative, triggering transactions and the document manifest."""
        ...

    async def get_document(self, ctx: CallContext, alert_id: str, doc_id: str) -> Document:
        """`GET /v1/alerts/{alert_id}/documents/{doc_id}`. Refuses a document outside that alert's manifest."""
        ...

    async def get_transaction(self, ctx: CallContext, tx_id: str) -> Transaction:
        """`GET /v1/transactions/{tx_id}`."""
        ...

    async def get_account(self, ctx: CallContext, account_id: str) -> Account:
        """`GET /v1/accounts/{account_id}`: holder, bank and whether the account is at Northmarsh."""
        ...

    async def list_account_transactions(
        self, ctx: CallContext, account_id: str, date_from: dt.date, date_to: dt.date
    ) -> AccountLedger:
        """`GET /v1/accounts/{account_id}/transactions`, both dates included.

        Never sent for an account outside the bank. Asks for one day more on each side and filters in code.
        """
        ...

    async def get_entity(self, ctx: CallContext, entity_id: str) -> Company | Person:
        """`GET /v1/entities/{entity_id}`."""
        ...

    async def get_relationships(self, ctx: CallContext, entity_id: str) -> Relationships:
        """`GET /v1/entities/{entity_id}/relationships`: direct owners, directors, holdings, directorships."""
        ...

    async def list_entity_accounts(self, ctx: CallContext, entity_id: str) -> EntityAccounts:
        """`GET /v1/entities/{entity_id}/accounts`."""
        ...

    async def search_entities(
        self, ctx: CallContext, name: str | None = None, address: str | None = None
    ) -> EntitySearch:
        """`GET /v1/entities?name=` or `?address=`. Exactly one of the two is given. Query text is URL-encoded."""
        ...

    async def get_kyc(self, ctx: CallContext, customer_id: str) -> KycProfile:
        """`GET /v1/kyc/{customer_id}`: the profile as recorded at onboarding."""
        ...

    async def search_screening(self, ctx: CallContext, name: str) -> ScreeningSearch:
        """`POST /v1/screening/search`. One attempt; never retried here. The caller records the attempt first."""
        ...

    async def search_media(self, ctx: CallContext, query: str) -> MediaSearch:
        """`GET /v1/media/search`."""
        ...

    async def get_article(self, ctx: CallContext, article_id: str) -> Article:
        """`GET /v1/media/{article_id}`."""
        ...

    async def list_policies(self, ctx: CallContext) -> PolicyList:
        """`GET /v1/policies`."""
        ...

    async def get_policy(self, ctx: CallContext, policy_id: str) -> Policy:
        """`GET /v1/policies/{policy_id}`."""
        ...

    async def post_review(self, ctx: CallContext, alert_id: str, draft: Draft) -> ReviewReceipt:
        """`POST /v1/reviews`. Retried only when the connection was never made; any other silence is held."""
        ...

    async def get_review(self, ctx: CallContext, review_id: str) -> Review:
        """`GET /v1/reviews/{review_id}`."""
        ...

    async def health(self, ctx: CallContext) -> Health:
        """`GET /health`."""
        ...
