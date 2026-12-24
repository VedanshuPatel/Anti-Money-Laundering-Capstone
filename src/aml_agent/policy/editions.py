"""The edition check: which procedures are in force, and whether the rule code was written for them (plan §5)."""

import datetime as dt
import hashlib
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from aml_agent.contracts import Edition, EditionResult, EditionStatus, Policy, PolicyFamily, RecordInvalid
from aml_agent.policy.rulings import Rulings
from aml_agent.policy.settings_table import (
    AlertParameters,
    EditionSettings,
    ScreeningParameters,
    SettingsTable,
)

FAMILY_PREFIX: Final = {PolicyFamily.ALERT: "POL-ALERT-", PolicyFamily.SCREENING: "POL-SCREEN-"}
"""Only these two families are ever candidates."""
DEFAULT_SCREENING_POLICY: Final = "POL-SCREEN-2026"

_EFFECTIVE = re.compile(r"^Effective (\d{4}-\d{2}-\d{2})(?: through (\d{4}-\d{2}-\d{2}))?\.", re.MULTILINE)


# ---------- the check ----------
def check_editions(
    review_date: dt.date,
    rule_id: str,
    policies: Sequence[Policy],
    settings_table: SettingsTable,
    *,
    screening_policy: str = DEFAULT_SCREENING_POLICY,
) -> EditionResult:
    """The alert and screening procedures in force on the review date, each known, changed or new.

    A family with none in force has no edition in the result, and one with several has them all. What either means
    for the alert is decided downstream. The alert procedure follows its effective dates. Client Q1 fixes the
    screening procedure for all in-scope reviews (OP-04). The engine checks rule coverage separately (OP-33).
    """
    editions = [
        Edition(
            policy_id=policy.policy_id,
            family=family,
            status=edition_status(policy, settings_table),
            text_fingerprint=hashlib.sha256(policy.text.text.encode()).hexdigest(),
        )
        for family, prefix in FAMILY_PREFIX.items()
        for policy in sorted(policies, key=lambda item: item.policy_id)
        if policy.policy_id.startswith(prefix) and _in_force(policy, review_date, screening_policy)
    ]
    return EditionResult(policy_ids=tuple(edition.policy_id for edition in editions), editions=tuple(editions))


def policies_in_force(
    policies: Sequence[Policy], day: dt.date, *, screening_policy: str = DEFAULT_SCREENING_POLICY
) -> dict[str, str]:
    """OP-45 keeps every effective policy family for the independent reading."""
    if day < dt.date(2025, 1, 1):
        raise RecordInvalid("Policy", day.isoformat(), ("review_date",))
    return {
        p.policy_id: p.text.text
        for p in sorted(policies, key=lambda p: p.policy_id)
        if _in_force(p, day, screening_policy)
    }


def _in_force(policy: Policy, day: dt.date, screening_policy: str = DEFAULT_SCREENING_POLICY) -> bool:
    """Apply client Q1 to screening and use inclusive effective dates for other policies."""
    if day >= dt.date(2025, 1, 1) and policy.policy_id.startswith(FAMILY_PREFIX[PolicyFamily.SCREENING]):
        return policy.policy_id == screening_policy
    header = policy.text.text.split("\n## ", 1)[0]
    found = _EFFECTIVE.search(header)
    if found is None:
        raise RecordInvalid("Policy", policy.policy_id, ("text",))
    try:
        first = dt.date.fromisoformat(found[1])
        last = dt.date.fromisoformat(found[2]) if found[2] else dt.date.max
    except ValueError:
        raise RecordInvalid("Policy", policy.policy_id, ("text",)) from None
    return first <= day <= last


def _spaced(text: str) -> str:
    return " ".join(text.split())


def edition_status(policy: Policy, table: SettingsTable) -> EditionStatus:
    """Whether a policy still holds every sentence the settings table quotes from it."""
    settings = table.editions.get(policy.policy_id)
    if settings is None:
        return EditionStatus.NEW
    live = _spaced(policy.text.text)
    quoted = all(_spaced(sentence) in live for sentence in settings.sentences)
    return EditionStatus.KNOWN if quoted else EditionStatus.CHANGED


def edition_of(editions: EditionResult, family: PolicyFamily) -> Edition | None:
    """The edition of a family in force, or None. When several are, the one with the highest ID."""
    found = [edition for edition in editions.editions if edition.family is family]
    return max(found, key=lambda edition: edition.policy_id, default=None)


# ---------- the parameters ----------
@dataclass(frozen=True)
class Parameters:
    """What the agents and the engine run on: each edition's rule set and numbers, and the rulings."""

    alert_rules: str
    alert: AlertParameters
    screening_rules: str
    screening: ScreeningParameters
    rulings: Rulings


def _settings(edition: Edition, table: SettingsTable) -> EditionSettings:
    return table.editions.get(edition.policy_id) or table.latest(edition.family)


def parameters_in_force(editions: EditionResult, table: SettingsTable, rulings: Rulings) -> Parameters | None:
    """The numbers of the procedures in force, or None when either family has none.

    A changed edition keeps its reviewed numbers and a new one takes those of the latest reviewed edition of its
    family, so the facts are still gathered (OP-44). `Edition.status` says that the numbers are provisional.
    """
    alert, screening = (edition_of(editions, family) for family in (PolicyFamily.ALERT, PolicyFamily.SCREENING))
    if alert is None or screening is None:
        return None
    alert_settings, screening_settings = _settings(alert, table), _settings(screening, table)
    alert_numbers, screening_numbers = alert_settings.parameters, screening_settings.parameters
    assert isinstance(alert_numbers, AlertParameters)  # the table checks each entry's family at load
    assert isinstance(screening_numbers, ScreeningParameters)
    return Parameters(
        alert_rules=alert_settings.rules,
        alert=alert_numbers,
        screening_rules=screening_settings.rules,
        screening=screening_numbers,
        rulings=rulings,
    )
