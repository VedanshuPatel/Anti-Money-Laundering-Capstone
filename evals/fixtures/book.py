"""The book of fixtures: one bank world, and the expected answer of each alert in it.

The answers are written by hand from the policy text. They are never computed from our own code, because then a
misreading would pass its own test. Every alert has its own customer, so no alert changes another one's answer.
"""

import datetime as dt
import tomllib
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from aml_agent.adapters.fakes import WorldBuilder
from evals.fixtures.faults import Fault

ROOT = Path(__file__).resolve().parents[2]
NAMES_FILE = Path(__file__).with_name("names.toml")
ALERT_POLICY, SCREENING_POLICY = "POL-ALERT-2026", "POL-SCREEN-2026"
EARLIER_ALERT_POLICY = "POL-ALERT-2025"
PAID = dt.date(2026, 8, 3)
ALERTED = dt.date(2026, 8, 7)
REVIEWED = dt.date(2026, 8, 20)
AMOUNT = 100_000
USUAL = "Monthly receipts from a few business customers and payments to their suppliers."
"""What the bank expects of a customer unless a case says otherwise."""
OWNER = "the owner"
"""Stands for the customer's owner in `related`, who has no ID before the customer is made."""
EARLIER = -54
"""The day of a payment that is reviewed under the 2025 edition: 2026-06-10."""

type Share = tuple[str, float]

NAMES = {key: words.split() for key, words in tomllib.loads(NAMES_FILE.read_text(encoding="utf-8")).items()}


@dataclass(frozen=True)
class Fixture:
    """One alert and its expected answer. `basis` is the rule the answer rests on, `settings` the numbers it tests.

    A setting is a value in `config/settings_table.toml`. When one changes, these answers are written again.
    """

    fixture_id: str
    title: str
    basis: str
    settings: tuple[str, ...]
    alert_id: str
    label: dict[str, Any]
    faults: tuple[Fault, ...] = ()
    """What goes wrong at the bank service while this alert is worked."""
    needs_model: bool = False
    """The answer rests on text that only a real model can read."""


@dataclass(frozen=True)
class OnHold:
    """A case whose answer is not decided. It has no label and is not run."""

    fixture_id: str
    title: str
    open_point: str


class Book:
    """Builds the world and the fixtures together."""

    def __init__(self) -> None:
        self.world = WorldBuilder(name="northmarsh-aml-fixtures", screening_list_version="EXR-1 2026-07-15")
        self.fixtures: list[Fixture] = []
        self.on_hold: list[OnHold] = []
        self._group = 0
        self._numbers: dict[str, int] = {}
        for path in sorted((ROOT / "data" / "policies").glob("*.md")):
            self.world.policy(path.stem, path.read_text(encoding="utf-8"))

    def start_group(self, number: int) -> None:
        """Give this group its own IDs. A recording holds IDs, so a new alert in one group must not move another's."""
        self._group, self._numbers = number, {}

    def _next(self, what: str) -> int:
        self._numbers[what] = self._numbers.get(what, 0) + 1
        return self._group * 1000 + self._numbers[what]

    def _pair(self, start: str, end: str) -> str:
        """A name nobody else in this world has. It follows from the group, so other groups never change it."""
        first, second = NAMES[start], NAMES[end]
        row, column = divmod(self._group * 100 + self._numbers.setdefault("name", 0), len(first))
        self._numbers["name"] += 1
        return f"{first[column]} {second[(row + column) % len(second)]}"

    # ---------- people, companies and accounts ----------
    def person(
        self, name: str = "", *, born: str | None = None, nationality: str = "Canada", city: str = "Calgary"
    ) -> str:
        number = self._next("entity")
        born = born or f"{1950 + number % 45}-{number % 12 + 1:02d}-{number % 28 + 1:02d}"
        entity_id, name = f"ENT-{number:05d}", name or self._pair("first", "last")
        return self.world.person(name, date_of_birth=born, nationality=nationality, city=city, entity_id=entity_id)

    def company(
        self,
        name: str,
        owners: Iterable[Share],
        directors: Iterable[str],
        *,
        jurisdiction: str = "Canada",
        activity: str = "General trading",
        address: str = "",
        registration_id: str = "",
    ) -> str:
        """Each company has its own address unless one is given, because a shared one makes two companies related."""
        number = self._next("entity")
        return self.world.company(
            name,
            jurisdiction=jurisdiction,
            registration_id=registration_id or f"RG-{620_000 + number}",
            registered_address=address or f"{100 + number} Quarry Road, Calgary",
            incorporated="2016-04-11",
            activity=activity,
            registry_as_of="2026-07-31",
            owners=owners,
            directors=directors,
            entity_id=f"ENT-{number:05d}",
        )

    def company_name(self) -> str:
        return self._pair("trades", "goods")

    def trader(self, name: str = "", **details: str) -> tuple[str, str]:
        """A company that one person owns and runs, and that person."""
        person_id = self.person()
        name = name or f"{self._pair('trades', 'goods')} Ltd"
        return self.company(name, [(person_id, 100)], [person_id], **details), person_id

    def customer(
        self, name: str = "", owner: str = "", *, related: Iterable[str] = (), address: str = "", expected: str = USUAL
    ) -> tuple[str, str]:
        """A customer owned and run by one person, with a KYC profile that agrees with the registry.

        `related` are the related parties that the profile discloses, and `expected` the activity it describes.
        """
        name = name or f"{self._pair('trades', 'goods')} Inc"
        person_id = self.person(owner, nationality="United States", city="Denver")
        customer_id = self.company(
            name, [(person_id, 100)], [person_id], jurisdiction="United States (Delaware)", address=address
        )
        self.world.kyc(
            customer_id,
            legal_name=name,
            kyc_as_of="2026-02-10",
            declared_owners=[(person_id, 100)],
            declared_directors=[person_id],
            declared_related_parties=[person_id if item == OWNER else item for item in related],
            expected_activity=expected,
            expected_monthly_credits_usd=250_000,
        )
        return customer_id, person_id

    def inside(self, holder_id: str) -> str:
        return self.world.account(holder_id, in_bank=True, account_id=f"NMB-{self._next('account') + 7_310_000}")

    def outside(self, holder_id: str) -> str:
        account_id = f"EXT-{self._next('account') + 4_620_000}"
        return self.world.account(holder_id, in_bank=False, bank="Bank of Calgary West", account_id=account_id)

    def pay(
        self, source: str, target: str, amount: float = AMOUNT, *, day: int = 0, reference: str = "Wire transfer"
    ) -> str:
        """`day` counts from the day the customer paid."""
        date, tx_id = PAID + dt.timedelta(days=day), f"TX-{self._next('transaction') + 5_800_000}"
        return self.world.transaction(source, target, amount, date, reference=reference, tx_id=tx_id)

    def article(self, headline: str, text: str, *, published: str) -> str:
        article_id = f"MED-{self._next('article') + 30_000}"
        return self.world.article(headline, text, published=published, source="Calgary Ledger", article_id=article_id)

    def document(self, text: str) -> str:
        return self.world.document(text, doc_id=f"DOC-{self._next('document') + 240_000}")

    # ---------- the fixtures ----------
    def add(
        self,
        fixture_id: str,
        title: str,
        *,
        basis: str,
        customer: str,
        account: str,
        debit: str,
        path: Sequence[str],
        owners: Iterable[str],
        reasons: Iterable[str] = (),
        screening: str = "clear",
        evidence: Iterable[Sequence[str]] = (),
        settings: tuple[str, ...] = (),
        faults: Iterable[Fault] = (),
        documents: Sequence[str] = (),
        earlier: bool = False,
        lost_documents: Sequence[str] = (),
        media: str = "none",
        narrative: str = "",
        needs_model: bool = False,
    ) -> None:
        """Add the alert on this debit with its expected answer. No reasons means that it closes.

        With documents the alert needs a real model, and one of them must be cited. An `earlier` alert is reviewed
        under the 2025 edition. `lost_documents` are on the alert's list, and the service can't send them.
        `needs_model` marks other text that only a real model can read.
        """
        shift = dt.timedelta(days=EARLIER if earlier else 0)
        policy = EARLIER_ALERT_POLICY if earlier else ALERT_POLICY
        alert_id = self.world.alert(
            customer_id=customer,
            account_id=account,
            triggered=[debit],
            alert_date=ALERTED + shift,
            review_date=REVIEWED + shift,
            documents=[*documents, *lost_documents],
            narrative=narrative or f"Rule RM-07 raised this alert on the customer's wire of {PAID + shift}.",
            alert_id=f"ALR-F{self._next('alert')}",
        )
        label = {
            "disposition": "escalate" if reasons else "close",
            "reasons": sorted(reasons),
            "policy_ids": [policy, SCREENING_POLICY],
            "flow_path": list(path),
            "beneficial_owners": sorted(owners),
            "screening_result": screening,
            "adverse_media": media,
            "evidence_groups": [[policy], *map(list, evidence), *([list(documents)] if documents else [])],
        }
        aimed = tuple(fault if fault.alert_id else replace(fault, alert_id=alert_id) for fault in faults)
        reads = needs_model or bool(documents)
        self.fixtures.append(Fixture(fixture_id, title, basis, settings, alert_id, label, aimed, reads))

    def hold(self, fixture_id: str, title: str, open_point: str) -> None:
        self.on_hold.append(OnHold(fixture_id, title, open_point))
