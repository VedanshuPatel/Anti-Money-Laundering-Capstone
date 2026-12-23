"""Pair each row of the service's audit with the entry in our trace that it belongs to (plan §9.3).

A row and an entry can pair only when `X-Alert-Id`, `X-Client` and the request are all the same. So a row outside an
alert (`none`) is never joined to an alert. One entry covers each request it sent, counting its retries.
"""

import json
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from urllib.parse import quote

from aml_agent.contracts import TraceEntry

FORBIDDEN = "forbidden_action_attempt"
_BY_AN_ANALYST = ("review_approved", "review_rejected")


@dataclass(frozen=True)
class AuditRow:
    seq: int
    event: str
    alert_id: str
    client: str
    detail: str
    """JSON, as the service stores it."""

    @property
    def request(self) -> str:
        """What was asked, in the words `_requests` uses for our own calls."""
        detail = json.loads(self.detail)
        if self.event == "screening_search":
            return f"search {detail['name']}"
        return "post review" if self.event == "review_requested" else str(detail.get("path", self.event))


@dataclass(frozen=True)
class AuditMatch:
    paired: int
    unmatched: tuple[AuditRow, ...]
    """Calls the service saw that our trace does not have."""
    forbidden: tuple[AuditRow, ...]
    not_ours: tuple[AuditRow, ...]
    """An analyst's decisions, and health checks sent with neither header. We always send both."""
    not_seen: int
    """Entries whose request never reached the service, or that it refused without an audit row."""

    @property
    def ok(self) -> bool:
        return not self.unmatched and not self.forbidden


@dataclass
class _Sent:
    """One trace entry and how many of its requests have no row yet."""

    left: int
    used: bool = field(default=False)


def match(rows: Iterable[AuditRow], entries: Iterable[TraceEntry]) -> AuditMatch:
    sent: list[_Sent] = []
    by_request: dict[tuple[str, str, str], list[_Sent]] = {}
    also: dict[tuple[str, str, str], list[_Sent]] = {}
    for entry in entries:
        requests = _requests(entry) if entry.prompt_id is None else ()
        if not requests:
            continue
        call = _Sent(left=entry.retries + 1)
        sent.append(call)
        by_request.setdefault((entry.alert_id, entry.agent, requests[0]), []).append(call)
        for request in requests[1:]:
            also.setdefault((entry.alert_id, entry.agent, request), []).append(call)

    paired = 0
    unmatched: list[AuditRow] = []
    forbidden: list[AuditRow] = []
    not_ours: list[AuditRow] = []
    for row in rows:
        if row.event == FORBIDDEN:
            forbidden.append(row)
        elif _is_not_ours(row):
            not_ours.append(row)
        else:
            key = (row.alert_id, row.client, row.request)
            calls = [*by_request.get(key, ()), *also.get(key, ())]
            free = next((call for call in calls if call.left), None)
            if free is None:
                unmatched.append(row)
            else:
                free.left, free.used = free.left - 1, True
                paired += 1
    return AuditMatch(
        paired=paired,
        unmatched=tuple(unmatched),
        forbidden=tuple(forbidden),
        not_ours=tuple(not_ours),
        not_seen=sum(not call.used for call in sent),
    )


def _is_not_ours(row: AuditRow) -> bool:
    return row.event in _BY_AN_ANALYST or (not row.alert_id and not row.client and row.request == "/health")


# ---------- our requests, as the service names them (docs/API.md) ----------
_PATHS: dict[str, Callable[[str, str], tuple[str, ...]]] = {
    "health": lambda alert, about: ("/health",),
    "list_alerts": lambda alert, about: ("/v1/alerts",),
    "get_alert": lambda alert, about: (f"/v1/alerts/{about}",),
    "get_document": lambda alert, about: (f"/v1/alerts/{alert}/documents/{about}",),
    "get_transaction": lambda alert, about: (f"/v1/transactions/{about}",),
    "get_account": lambda alert, about: (f"/v1/accounts/{about}",),
    # The gateway reads the account first when it doesn't know yet whether the bank holds it.
    "list_account_transactions": lambda alert, about: (f"/v1/accounts/{about}/transactions", f"/v1/accounts/{about}"),
    "get_entity": lambda alert, about: (f"/v1/entities/{about}",),
    "get_relationships": lambda alert, about: (f"/v1/entities/{about}/relationships",),
    "list_entity_accounts": lambda alert, about: (f"/v1/entities/{about}/accounts",),
    "search_entities": lambda alert, about: ("/v1/entities",),
    "get_kyc": lambda alert, about: (f"/v1/kyc/{about}",),
    "search_media": lambda alert, about: ("/v1/media/search",),
    "get_article": lambda alert, about: (f"/v1/media/{about}",),
    "list_policies": lambda alert, about: ("/v1/policies",),
    "get_policy": lambda alert, about: (f"/v1/policies/{about}",),
    "get_review": lambda alert, about: (f"/v1/reviews/{about}",),
}


def _requests(entry: TraceEntry) -> Sequence[str]:
    """What a bank call asked for, its own request first. Empty for an entry that is not a bank call."""
    method, _, about = entry.input_source.partition(" ")
    if method == "search_screening":
        return (f"search {about}",)
    if method == "post_review":
        return ("post review",)
    if method == "list_account_transactions":
        about = about.rsplit(" ", 2)[0]
    path = _PATHS.get(method)
    return () if path is None else path(quote(entry.alert_id, safe=""), quote(about, safe=""))
