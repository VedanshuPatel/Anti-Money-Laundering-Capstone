"""Client and team rulings: rule choices that no single policy number states (docs/architecture.md section 7)."""

import datetime as dt
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field

from aml_agent.contracts import Contract
from aml_agent.policy._toml import Written, load_toml


class Ruling[V](Contract):
    """A value, the rule it stands for, and who made it: a client answer or an answered open point."""

    value: V
    rule: Written
    source: Written
    open_point: Written | None = None
    fixture: Written | None = None


class FunnelRulings(Contract):
    lookback_days: Ruling[int]
    window_edge: Ruling[Literal["inclusive", "exclusive"]]
    unclear_activity: Ruling[Literal["applies", "does_not_apply"]]
    related_sender: Ruling[Literal["registry_or_kyc"]]
    unknown_sender: Ruling[Literal["not_counted"]]
    late_kyc: Ruling[Literal["not_used"]]


class RelatedRulings(Contract):
    shared_owner_2025: Ruling[Literal["direct", "effective"]]
    customer_owner: Ruling[Literal["related_owner_min_pct"]]
    address: Ruling[Literal["ignore_case_spacing_punctuation"]]
    late_kyc_2025_until: Ruling[dt.date]


class RoundTripRulings(Contract):
    holders_2026: Ruling[Literal["different", "listed"]]
    final_holder_2025: Ruling[Literal["counted", "not_counted"]]


class SanctionsRulings(Contract):
    customer_is_path_entity: Ruling[bool]


class AuthorityRulings(Contract):
    ambiguous_date: Ruling[Literal["unstated"]]
    callback_no_validity: Ruling[Literal["require_stated_coverage"]]
    last_valid_day: Ruling[Literal["inclusive"]]
    unstated_contact_source: Ruling[Literal["accept_2025_only"]]
    missing_invoice: Ruling[Literal["require_alternative"]]
    account_format: Ruling[Literal["ignore_spaces_and_hyphens"]]
    conflicting_records: Ruling[Literal["latest_reliable"]]
    unclear_purpose: Ruling[Literal["flag_without_reason"]]


class NarrativeRuling[V](Ruling[V]):
    flag: Written
    report_in: Literal["narrative"]
    blocks_closure: bool | None = None


NameThreshold = Annotated[float, Field(gt=0, le=1)]


class ScreeningRulings(Contract):
    in_scope_policy: Ruling[Literal["POL-SCREEN-2026"]]
    company_missing: NarrativeRuling[Literal["discount_and_flag"]]
    person_name_agrees: NarrativeRuling[NameThreshold]
    company_name_agrees: Ruling[NameThreshold]
    country_normalize: Ruling[Literal["us_state_suffix"]]
    company_conflict: NarrativeRuling[Literal["confirm_and_flag"]]


class MediaRulings(Contract):
    age_tolerance: Ruling[int]


class WritingRulings(Contract):
    routing_2025: Ruling[Literal["use_2026_routes"]]
    review_scope: Ruling[Literal["all_in_force"]]


class Rulings(Contract):
    writing: WritingRulings
    funnel: FunnelRulings
    related: RelatedRulings
    round_trip: RoundTripRulings
    sanctions: SanctionsRulings
    authority: AuthorityRulings
    screening: ScreeningRulings
    media: MediaRulings


def load_rulings(path: Path | str) -> Rulings:
    """Read and check every ruling. Raises `ConfigInvalid` before anything runs."""
    return load_toml(path, Rulings)
