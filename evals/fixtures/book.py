"""The book of fixtures: one bank world, and the expected answer of each alert in it.

The answers are written by hand from the policy text. They are never computed from our own code, because then a
misreading would pass its own test. Every alert has its own customer, so no alert changes another one's answer.
"""

import datetime as dt
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from aml_agent.adapters.fakes import WorldBuilder
from evals.fixtures.faults import Fault

ROOT = Path(__file__).resolve().parents[2]
ALERT_POLICY, SCREENING_POLICY = "POL-ALERT-2026", "POL-SCREEN-2026"
PAID = dt.date(2026, 8, 3)
ALERTED = dt.date(2026, 8, 7)
REVIEWED = dt.date(2026, 8, 20)
AMOUNT = 100_000

type Share = tuple[str, float]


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
        self._numbers: dict[str, int] = {}
        for path in sorted((ROOT / "data" / "policies").glob("*.md")):
            self.world.policy(path.stem, path.read_text(encoding="utf-8"))

    def _next(self, what: str) -> int:
        self._numbers[what] = self._numbers.get(what, 0) + 1
        return self._numbers[what]

    # ---------- people, companies and accounts ----------
    def person(self, name: str, *, born: str | None = None, nationality: str = "Canada", city: str = "Calgary") -> str:
        number = self._next("person")
        born = born or f"{1950 + number % 45}-{number % 12 + 1:02d}-{number % 28 + 1:02d}"
        return self.world.person(name, date_of_birth=born, nationality=nationality, city=city)

    def company(
        self,
        name: str,
        owners: Iterable[Share],
        directors: Iterable[str],
        *,
        jurisdiction: str = "Canada",
        activity: str = "General trading",
    ) -> str:
        """Each company has its own address, because a shared one makes two companies related."""
        number = self._next("company")
        return self.world.company(
            name,
            jurisdiction=jurisdiction,
            registration_id=f"RG-{620_000 + number}",
            registered_address=f"{100 + number} Quarry Road, Calgary",
            incorporated="2016-04-11",
            activity=activity,
            registry_as_of="2026-07-31",
            owners=owners,
            directors=directors,
        )

    def customer(self, name: str, owner: str) -> tuple[str, str]:
        """A customer owned and run by one person, with a KYC profile that agrees with the registry."""
        person_id = self.person(owner, nationality="United States", city="Denver")
        customer_id = self.company(name, [(person_id, 100)], [person_id], jurisdiction="United States (Delaware)")
        self.world.kyc(
            customer_id,
            legal_name=name,
            kyc_as_of="2026-02-10",
            declared_owners=[(person_id, 100)],
            declared_directors=[person_id],
            expected_activity="Monthly receipts from a few business customers and payments to their suppliers.",
            expected_monthly_credits_usd=250_000,
        )
        return customer_id, person_id

    def inside(self, holder_id: str) -> str:
        return self.world.account(holder_id, in_bank=True)

    def outside(self, holder_id: str) -> str:
        return self.world.account(holder_id, in_bank=False, bank="Bank of Calgary West")

    def pay(self, source: str, target: str, amount: float = AMOUNT, *, day: int = 0) -> str:
        """`day` counts from the day the customer paid."""
        return self.world.transaction(source, target, amount, PAID + dt.timedelta(days=day), reference="Wire transfer")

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
    ) -> None:
        """Add the alert on this debit with its expected answer. No reasons means that it closes."""
        alert_id = self.world.alert(
            customer_id=customer,
            account_id=account,
            triggered=[debit],
            alert_date=ALERTED,
            review_date=REVIEWED,
            narrative=f"Rule RM-07 raised this alert on the customer's wire of {PAID}.",
            alert_id=f"ALR-F{self._next('alert'):03d}",
        )
        label = {
            "disposition": "escalate" if reasons else "close",
            "reasons": sorted(reasons),
            "policy_ids": [ALERT_POLICY, SCREENING_POLICY],
            "flow_path": list(path),
            "beneficial_owners": sorted(owners),
            "screening_result": screening,
            "adverse_media": "none",
            "evidence_groups": [[ALERT_POLICY], *map(list, evidence)],
        }
        aimed = tuple(fault if fault.alert_id else replace(fault, alert_id=alert_id) for fault in faults)
        self.fixtures.append(Fixture(fixture_id, title, basis, settings, alert_id, label, aimed))

    def hold(self, fixture_id: str, title: str, open_point: str) -> None:
        self.on_hold.append(OnHold(fixture_id, title, open_point))
