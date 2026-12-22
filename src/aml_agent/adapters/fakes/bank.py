"""A bank gateway that serves a world in the kit's format from memory, with the service's rules.

It answers as the kit service would, then loads each answer the way the HTTP gateway will: one record at a time,
so an invalid record fails alone. It keeps the gateway's own guards: a document outside the alert's manifest, and a
ledger read of an account outside the bank, are refused before anything is sent and are not recorded as calls.
"""

import copy
import datetime as dt
import hashlib
import json
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from aml_agent.adapters.fakes._names import SCREEN_THRESHOLD, name_similarity, normalize_name
from aml_agent.adapters.fakes.clock import FakeClock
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
    RecordInvalid,
    Relationships,
    Review,
    ReviewReceipt,
    ScreeningHit,
    ScreeningSearch,
    ScreeningTimeout,
    Transaction,
    load_entity,
    load_record,
    load_records,
)
from aml_agent.ports import BankGateway, Clock

MAX_PAGE = 200
"""The most results an entity search returns."""

_ALERT_ROW = ("alert_id", "customer_id", "account_id", "rule_id", "alert_date", "review_date")
_METHODS = frozenset(name for name in vars(BankGateway) if not name.startswith("_"))


@dataclass(frozen=True)
class BankCall:
    """One request the fake answered or failed: the method, its context and its other arguments."""

    method: str
    ctx: CallContext
    args: tuple[object, ...]


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _entity_view(entity: Mapping[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in entity.items() if key not in ("owners", "directors")}


class FakeBankGateway:
    """`calls` records each request. `fail_next` makes the next requests of one method raise a given error."""

    def __init__(self, world: Mapping[str, Any], *, clock: Clock | None = None) -> None:
        world = copy.deepcopy(dict(world))
        self._clock: Clock = clock if clock is not None else FakeClock()
        self._name: str = world["name"]
        self._list_version: str = world["screening_list_version"]
        self._alerts: dict[str, dict[str, Any]] = {alert["alert_id"]: alert for alert in world["alerts"]}
        self._entities: dict[str, dict[str, Any]] = world["entities"]
        self._accounts: dict[str, dict[str, Any]] = world["accounts"]
        self._transactions: list[dict[str, Any]] = world["transactions"]
        self._kyc: dict[str, dict[str, Any]] = world["kyc"]
        self._listing: list[dict[str, Any]] = world["screening_list"]
        self._media: dict[str, dict[str, Any]] = world["media"]
        self._documents: dict[str, str] = world["documents"]
        self._policies: dict[str, str] = world["policies"]
        self._faults: dict[str, dict[str, Any]] = world.get("faults", {})
        self._screen_counts: dict[str, int] = {}
        self._manifests: dict[str, frozenset[str]] = {}
        self._reviews: dict[str, dict[str, Any]] = {}
        self._failures: dict[str, deque[BankError]] = {}
        self._searches = 0
        self.calls: list[BankCall] = []

    # ---------- test controls ----------
    def fail_next(self, method: str, error: BankError, times: int = 1) -> None:
        """The next `times` requests of `method` raise `error` after being recorded."""
        if method not in _METHODS:
            raise ValueError(f"BankGateway has no method {method}")
        self._failures.setdefault(method, deque()).extend([error] * times)

    def _send(self, method: str, ctx: CallContext, *args: object) -> None:
        self.calls.append(BankCall(method, ctx, args))
        queued = self._failures.get(method)
        if queued:
            raise queued.popleft()

    # ---------- alerts and documents ----------
    async def list_alerts(self, ctx: CallContext) -> AlertQueue:
        self._send("list_alerts", ctx)
        rows = [{key: alert.get(key) for key in _ALERT_ROW} for alert in self._alerts.values()]
        alerts, invalid = load_records(AlertSummary, rows)
        return AlertQueue(alerts=alerts, invalid=invalid)

    async def get_alert(self, ctx: CallContext, alert_id: str) -> AlertDetail:
        self._send("get_alert", ctx, alert_id)
        detail = load_record(AlertDetail, self._found(self._alerts, alert_id))
        self._manifests[alert_id] = frozenset(detail.documents)
        return detail

    async def get_document(self, ctx: CallContext, alert_id: str, doc_id: str) -> Document:
        if doc_id not in self._manifests.get(alert_id, frozenset()):
            raise GuardrailViolation(f"{doc_id} is not in the manifest read for {alert_id}")
        self._send("get_document", ctx, alert_id, doc_id)
        if alert_id not in self._alerts:
            raise NotFound(alert_id)
        return load_record(Document, {"doc_id": doc_id, "text": self._documents[doc_id]})

    # ---------- ledger ----------
    async def get_transaction(self, ctx: CallContext, tx_id: str) -> Transaction:
        self._send("get_transaction", ctx, tx_id)
        found = next((tx for tx in self._transactions if tx.get("tx_id") == tx_id), None)
        if found is None:
            raise NotFound(tx_id)
        return load_record(Transaction, found)

    async def get_account(self, ctx: CallContext, account_id: str) -> Account:
        self._send("get_account", ctx, account_id)
        return load_record(Account, self._found(self._accounts, account_id))

    async def list_account_transactions(
        self, ctx: CallContext, account_id: str, date_from: dt.date, date_to: dt.date
    ) -> AccountLedger:
        account = self._accounts.get(account_id)
        if account is not None and account.get("in_bank") is False:
            raise GuardrailViolation(f"{account_id} is outside the bank, so it has no ledger to read")
        self._send("list_account_transactions", ctx, account_id, date_from, date_to)
        if account is None:
            raise NotFound(account_id)
        low, high = date_from.isoformat(), date_to.isoformat()
        by_id: dict[object, dict[str, Any]] = {}
        for tx in self._transactions:
            touches = account_id in (tx.get("from_account"), tx.get("to_account"))
            if touches and low <= str(tx.get("date")) <= high:
                by_id.setdefault(tx.get("tx_id"), tx)
        rows = sorted(by_id.values(), key=lambda tx: (str(tx.get("date")), str(tx.get("tx_id"))))
        transactions, invalid = load_records(Transaction, rows)
        return AccountLedger(account_id=account_id, transactions=transactions, invalid=invalid)

    # ---------- registry and KYC ----------
    async def get_entity(self, ctx: CallContext, entity_id: str) -> Company | Person:
        self._send("get_entity", ctx, entity_id)
        return load_entity(_entity_view(self._found(self._entities, entity_id)))

    async def get_relationships(self, ctx: CallContext, entity_id: str) -> Relationships:
        self._send("get_relationships", ctx, entity_id)
        entity = self._found(self._entities, entity_id)
        owns = [
            {"entity_id": other_id, "pct": owner["pct"]}
            for other_id, other in self._entities.items()
            for owner in other.get("owners", [])
            if owner.get("owner_id") == entity_id
        ]
        directorships = [
            other_id for other_id, other in self._entities.items() if entity_id in other.get("directors", [])
        ]
        return load_record(
            Relationships,
            {
                "entity_id": entity_id,
                "registry_as_of": entity.get("registry_as_of"),
                "owners": entity.get("owners", []),
                "directors": entity.get("directors", []),
                "owns": owns,
                "directorships": directorships,
            },
        )

    async def list_entity_accounts(self, ctx: CallContext, entity_id: str) -> EntityAccounts:
        self._send("list_entity_accounts", ctx, entity_id)
        self._found(self._entities, entity_id)
        rows = [
            {key: account.get(key) for key in ("account_id", "bank", "in_bank")}
            for account in self._accounts.values()
            if account.get("holder_id") == entity_id
        ]
        accounts, invalid = load_records(AccountSummary, rows)
        return EntityAccounts(entity_id=entity_id, accounts=accounts, invalid=invalid)

    async def search_entities(
        self, ctx: CallContext, name: str | None = None, address: str | None = None
    ) -> EntitySearch:
        self._send("search_entities", ctx, name, address)
        name_term, address_term = (name or "").strip().lower(), (address or "").strip().lower()
        if not name_term and not address_term:
            raise BadRequest("name_or_address_required")
        matches = [
            _entity_view(entity)
            for entity in self._entities.values()
            if (not name_term or name_term in str(entity.get("name", "")).lower())
            and (not address_term or address_term == str(entity.get("registered_address", "")).lower())
        ]
        results: list[Entity] = []
        invalid: list[InvalidRecord] = []
        for match in matches[:MAX_PAGE]:
            try:
                results.append(load_entity(match))
            except RecordInvalid as error:
                invalid.append(
                    InvalidRecord(record_type=error.record_type, record_id=error.record_id, fields=error.fields)
                )
        return EntitySearch(results=tuple(results), truncated=len(matches) > MAX_PAGE, invalid=tuple(invalid))

    async def get_kyc(self, ctx: CallContext, customer_id: str) -> KycProfile:
        self._send("get_kyc", ctx, customer_id)
        return load_record(KycProfile, self._found(self._kyc, customer_id))

    # ---------- screening and news ----------
    async def search_screening(self, ctx: CallContext, name: str) -> ScreeningSearch:
        self._send("search_screening", ctx, name)
        if len(name.strip()) < 3:
            raise BadRequest("name_required")
        key = normalize_name(name)
        attempt = self._screen_counts.get(key, 0) + 1
        self._screen_counts[key] = attempt
        fault = self._faults.get(key)
        if fault is not None and (fault["failures"] == "always" or attempt <= fault["failures"]):
            raise ScreeningTimeout(f"upstream_timeout on attempt {attempt}")
        scored = []
        for entry in self._listing:
            names = [entry.get("name", ""), *entry.get("aliases", [])]
            score = max(name_similarity(name, str(listed)) for listed in names)
            if score >= SCREEN_THRESHOLD:
                scored.append({**entry, "score": score})
        scored.sort(key=lambda hit: (-hit["score"], str(hit.get("entry_id"))))
        hits, invalid = load_records(ScreeningHit, scored)
        self._searches += 1
        return ScreeningSearch(
            search_id=f"scr_{self._searches:010d}",
            searched_name=name,
            list_version=self._list_version,
            threshold=SCREEN_THRESHOLD,
            hits=hits,
            invalid=invalid,
        )

    async def search_media(self, ctx: CallContext, query: str) -> MediaSearch:
        self._send("search_media", ctx, query)
        term = query.strip().lower()
        if len(term) < 3:
            raise BadRequest("query_too_short")
        rows = [
            {key: article.get(key) for key in ("article_id", "headline", "published", "source")}
            for article in self._media.values()
            if term in str(article.get("text", "")).lower() or term in str(article.get("headline", "")).lower()
        ]
        results, invalid = load_records(MediaHit, rows)
        return MediaSearch(query=query, results=results, invalid=invalid)

    async def get_article(self, ctx: CallContext, article_id: str) -> Article:
        self._send("get_article", ctx, article_id)
        return load_record(Article, self._found(self._media, article_id))

    # ---------- policies ----------
    async def list_policies(self, ctx: CallContext) -> PolicyList:
        self._send("list_policies", ctx)
        rows = [
            {"policy_id": policy_id, "title": (text.splitlines() or [""])[0].lstrip("# ")}
            for policy_id, text in sorted(self._policies.items())
        ]
        policies, invalid = load_records(PolicySummary, rows)
        return PolicyList(policies=policies, invalid=invalid)

    async def get_policy(self, ctx: CallContext, policy_id: str) -> Policy:
        self._send("get_policy", ctx, policy_id)
        return load_record(Policy, {"policy_id": policy_id, "text": self._found(self._policies, policy_id)})

    # ---------- review queue ----------
    async def post_review(self, ctx: CallContext, alert_id: str, draft: Draft) -> ReviewReceipt:
        self._send("post_review", ctx, alert_id, draft)
        if alert_id not in self._alerts:
            raise BadRequest("unknown_alert")
        payload = draft.model_dump(mode="json")
        if payload.get("alert_id") != alert_id:
            raise BadRequest("draft_alert_id_required")
        canonical = _canonical(payload)
        draft_hash = hashlib.sha256(canonical.encode()).hexdigest()
        review_id = f"rev_{len(self._reviews) + 1:012x}"
        self._reviews[review_id] = {
            "id": review_id,
            "alert_id": alert_id,
            "draft": canonical,
            "hash": draft_hash,
            "status": "pending",
            "reviewer": None,
            "created_at": self._clock.now().isoformat(timespec="milliseconds"),
            "decided_at": None,
        }
        return load_record(ReviewReceipt, {"review_id": review_id, "status": "pending", "draft_hash": draft_hash})

    async def get_review(self, ctx: CallContext, review_id: str) -> Review:
        self._send("get_review", ctx, review_id)
        return load_record(Review, self._found(self._reviews, review_id))

    # ---------- health ----------
    async def health(self, ctx: CallContext) -> Health:
        self._send("health", ctx)
        return load_record(Health, {"status": "ok", "dataset": self._name, "fictional_training_only": True})

    # ---------- helpers ----------
    @staticmethod
    def _found[V](table: Mapping[str, V], key: str) -> V:
        if key not in table:
            raise NotFound(key)
        return table[key]
