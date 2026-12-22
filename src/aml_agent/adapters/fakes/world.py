"""A small bank world in the kit's format, for tests.

`build()` returns the same structure the kit service loads, so one world can be served by `FakeBankGateway` and,
written to a file by a test, by the kit service itself. Each method returns the ID of what it added. IDs are
generated in the kit's formats unless one is given. Optional fields that are not given are left out of the record,
as a record missing them would be.
"""

import copy
import datetime as dt
from collections.abc import Iterable
from typing import Any, Literal

from aml_agent.adapters.fakes._names import normalize_name

type Day = str | dt.date
type Number = int | float
type Failures = int | Literal["always"]

IN_BANK_NAME = "Northmarsh Bank"
OUTSIDE_BANK_NAME = "Test Outside Bank"


def _day(value: Day | None) -> str | None:
    return value.isoformat() if isinstance(value, dt.date) else value


def _present(**fields: Any) -> dict[str, Any]:
    return {key: value for key, value in fields.items() if value is not None}


class WorldBuilder:
    """Adds people, companies, accounts, transactions, alerts and the rest, then builds the world."""

    def __init__(self, name: str = "test-world", screening_list_version: str = "TEST-LIST 2026-01-01") -> None:
        self._name = name
        self._list_version = screening_list_version
        self._alerts: dict[str, dict[str, Any]] = {}
        self._entities: dict[str, dict[str, Any]] = {}
        self._accounts: dict[str, dict[str, Any]] = {}
        self._transactions: dict[str, dict[str, Any]] = {}
        self._kyc: dict[str, dict[str, Any]] = {}
        self._listing: dict[str, dict[str, Any]] = {}
        self._media: dict[str, dict[str, Any]] = {}
        self._documents: dict[str, str] = {}
        self._policies: dict[str, str] = {}
        self._faults: dict[str, dict[str, Failures]] = {}
        self._counters: dict[str, int] = {}

    # ---------- IDs ----------
    @staticmethod
    def _free(given: str, taken: dict[str, Any]) -> str:
        if given in taken:
            raise ValueError(f"{given} is already in the world")
        return given

    def _new_id(self, given: str | None, prefix: str, width: int, taken: dict[str, Any]) -> str:
        if given is not None:
            return self._free(given, taken)
        while True:
            self._counters[prefix] = self._counters.get(prefix, 0) + 1
            candidate = f"{prefix}{self._counters[prefix]:0{width}d}"
            if candidate not in taken:
                return candidate

    # ---------- registry ----------
    def person(
        self,
        name: str,
        *,
        date_of_birth: Day | None = None,
        nationality: str | None = None,
        city: str | None = None,
        entity_id: str | None = None,
    ) -> str:
        entity_id = self._new_id(entity_id, "ENT-", 5, self._entities)
        self._entities[entity_id] = {
            "entity_id": entity_id,
            "type": "person",
            "name": name,
            **_present(date_of_birth=_day(date_of_birth), nationality=nationality, city=city),
        }
        return entity_id

    def company(
        self,
        name: str,
        *,
        jurisdiction: str | None = None,
        registration_id: str | None = None,
        registered_address: str | None = None,
        incorporated: Day | None = None,
        activity: str | None = None,
        registry_as_of: Day | None = None,
        owners: Iterable[tuple[str, Number]] = (),
        directors: Iterable[str] = (),
        entity_id: str | None = None,
    ) -> str:
        """`owners` are (owner ID, percent) pairs."""
        entity_id = self._new_id(entity_id, "ENT-", 5, self._entities)
        self._entities[entity_id] = {
            "entity_id": entity_id,
            "type": "company",
            "name": name,
            **_present(
                jurisdiction=jurisdiction,
                registration_id=registration_id,
                registered_address=registered_address,
                incorporated=_day(incorporated),
                activity=activity,
                registry_as_of=_day(registry_as_of),
            ),
            "owners": [{"owner_id": owner_id, "pct": pct} for owner_id, pct in owners],
            "directors": list(directors),
        }
        return entity_id

    # ---------- accounts and the ledger ----------
    def account(self, holder_id: str, *, in_bank: bool, bank: str | None = None, account_id: str | None = None) -> str:
        account_id = self._new_id(account_id, "NMB-" if in_bank else "EXT-", 7, self._accounts)
        self._accounts[account_id] = {
            "account_id": account_id,
            "holder_id": holder_id,
            "in_bank": in_bank,
            "bank": bank if bank is not None else (IN_BANK_NAME if in_bank else OUTSIDE_BANK_NAME),
        }
        return account_id

    def transaction(
        self,
        from_account: str,
        to_account: str,
        amount_usd: Number,
        date: Day,
        *,
        reference: str | None = None,
        tx_id: str | None = None,
    ) -> str:
        tx_id = self._new_id(tx_id, "TX-", 7, self._transactions)
        self._transactions[tx_id] = {
            "tx_id": tx_id,
            "date": _day(date),
            "from_account": from_account,
            "to_account": to_account,
            "amount_usd": amount_usd,
            **_present(reference=reference),
        }
        return tx_id

    def kyc(
        self,
        customer_id: str,
        *,
        kyc_as_of: Day,
        legal_name: str | None = None,
        declared_owners: Iterable[tuple[str, Number]] = (),
        declared_directors: Iterable[str] = (),
        declared_related_parties: Iterable[str] = (),
        expected_activity: str | None = None,
        expected_monthly_credits_usd: Number | None = None,
    ) -> str:
        """`declared_owners` are (person ID, percent) pairs. Returns the customer ID."""
        self._free(customer_id, self._kyc)
        self._kyc[customer_id] = {
            "customer_id": customer_id,
            **_present(legal_name=legal_name),
            "kyc_as_of": _day(kyc_as_of),
            "declared_owners": [{"person_id": person_id, "pct": pct} for person_id, pct in declared_owners],
            "declared_directors": list(declared_directors),
            "declared_related_parties": list(declared_related_parties),
            **_present(expected_activity=expected_activity, expected_monthly_credits_usd=expected_monthly_credits_usd),
        }
        return customer_id

    # ---------- alerts and documents ----------
    def document(self, text: str, *, doc_id: str | None = None) -> str:
        doc_id = self._new_id(doc_id, "DOC-", 6, self._documents)
        self._documents[doc_id] = text
        return doc_id

    def alert(
        self,
        *,
        customer_id: str,
        account_id: str,
        triggered: Iterable[str],
        alert_date: Day,
        review_date: Day,
        documents: Iterable[str] = (),
        rule_id: str = "RM-07",
        narrative: str | None = None,
        alert_id: str | None = None,
    ) -> str:
        """`triggered` lists the triggering transactions; the last is the debit to trace."""
        alert_id = self._new_id(alert_id, "ALR-W", 3, self._alerts)
        self._alerts[alert_id] = {
            "alert_id": alert_id,
            "customer_id": customer_id,
            "account_id": account_id,
            "rule_id": rule_id,
            "alert_date": _day(alert_date),
            "review_date": _day(review_date),
            **_present(narrative=narrative),
            "triggered_transactions": list(triggered),
            "documents": list(documents),
        }
        return alert_id

    # ---------- screening, news and policies ----------
    def list_entry(
        self,
        name: str,
        *,
        kind: Literal["person", "company"] = "person",
        aliases: Iterable[str] = (),
        date_of_birth: Day | None = None,
        nationality: str | None = None,
        registration_id: str | None = None,
        jurisdiction: str | None = None,
        program: str = "TEST restricted-parties list",
        listed_on: Day | None = None,
        entry_id: str | None = None,
    ) -> str:
        entry_id = self._new_id(entry_id, "EXR-", 5, self._listing)
        self._listing[entry_id] = {
            "entry_id": entry_id,
            "name": name,
            "aliases": list(aliases),
            "type": kind,
            **_present(
                date_of_birth=_day(date_of_birth),
                nationality=nationality,
                registration_id=registration_id,
                jurisdiction=jurisdiction,
            ),
            "program": program,
            **_present(listed_on=_day(listed_on)),
        }
        return entry_id

    def article(
        self, headline: str, text: str, *, published: Day, source: str = "Test Wire", article_id: str | None = None
    ) -> str:
        article_id = self._new_id(article_id, "MED-", 5, self._media)
        self._media[article_id] = {
            "article_id": article_id,
            "headline": headline,
            "published": _day(published),
            "source": source,
            "text": text,
        }
        return article_id

    def policy(self, policy_id: str, text: str) -> str:
        self._free(policy_id, self._policies)
        self._policies[policy_id] = text
        return policy_id

    def fault(self, name: str, *, failures: Failures) -> str:
        """Screening searches of this name fail with a timeout `failures` times, or always. Returns the fault's key."""
        key = normalize_name(name)
        self._faults[key] = {"failures": failures}
        return key

    # ---------- the world ----------
    def build(self) -> dict[str, Any]:
        """The world in the kit's format. Each call returns a new copy."""
        return copy.deepcopy(
            {
                "name": self._name,
                "version": "2.0",
                "screening_list_version": self._list_version,
                "alerts": list(self._alerts.values()),
                "entities": self._entities,
                "accounts": self._accounts,
                "transactions": list(self._transactions.values()),
                "kyc": self._kyc,
                "screening_list": list(self._listing.values()),
                "media": self._media,
                "documents": self._documents,
                "policies": self._policies,
                "faults": self._faults,
            }
        )
