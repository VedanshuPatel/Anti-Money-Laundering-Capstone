"""The settings table: one set of numbers per policy edition, each beside its policy sentence (plan §5)."""

from collections.abc import Mapping
from functools import cached_property
from pathlib import Path
from typing import Any, Final, Self

from pydantic import Field, ValidationError, model_validator

from aml_agent.contracts import Contract, ExactFraction, PolicyFamily
from aml_agent.policy._toml import Written, load_toml, problems


# ---------- the numbers each rule set needs ----------
class AlertParameters(Contract):
    """The numbers every alert procedure states. Percentages are exact, and `covered_rules` is the scope line."""

    covered_rules: tuple[str, ...]
    trace_window_days: int = Field(ge=0)
    trace_min_pct: ExactFraction
    trace_max_pct: ExactFraction
    related_owner_min_pct: ExactFraction


class Alert2025Parameters(AlertParameters):
    round_trip_min_intermediaries: int = Field(gt=0)


class Alert2026Parameters(AlertParameters):
    round_trip_min_holders: int = Field(gt=0)
    funnel_min_credits: int = Field(gt=0)
    funnel_min_senders: int = Field(gt=0)
    funnel_span_days: int = Field(gt=0)
    funnel_outflow_min_pct: ExactFraction
    funnel_outflow_days: int = Field(ge=0)


class ScreeningParameters(Contract):
    """`max_attempts` counts the first search."""

    max_attempts: int = Field(gt=0)


class Screen2024Parameters(ScreeningParameters):
    match_score_above: ExactFraction


class Screen2026Parameters(ScreeningParameters):
    screened_owner_min_pct: ExactFraction
    beneficial_owner_min_pct: ExactFraction
    person_min_identifiers: int = Field(gt=0)
    sanctions_exposure_min_pct: ExactFraction
    listed_party_min_pct: ExactFraction
    media_min_identifiers: int = Field(gt=0)


type EditionParameters = AlertParameters | ScreeningParameters

RULE_SETS: Final[Mapping[str, tuple[PolicyFamily, type[AlertParameters] | type[ScreeningParameters]]]] = {
    "POL-ALERT-2025": (PolicyFamily.ALERT, Alert2025Parameters),
    "POL-ALERT-2026": (PolicyFamily.ALERT, Alert2026Parameters),
    "POL-SCREEN-2024": (PolicyFamily.SCREENING, Screen2024Parameters),
    "POL-SCREEN-2026": (PolicyFamily.SCREENING, Screen2026Parameters),
}
"""The sets of rule functions the code has, named after the edition each was written for."""


# ---------- the table ----------
class SettingValue(Contract):
    value: Any
    sentence: Written


class EditionSettings(Contract):
    """One edition's entry. `rules` names the rule functions it uses, which may be another edition's (OP-43)."""

    family: PolicyFamily
    rules: str
    values: Mapping[str, SettingValue]

    @model_validator(mode="after")
    def _fits_its_rules(self) -> Self:
        if self.rules not in RULE_SETS:
            raise ValueError(f"no rule set is named {self.rules}")
        if RULE_SETS[self.rules][0] is not self.family:
            raise ValueError(f"{self.rules} is not a rule set of the {self.family} family")
        try:
            _ = self.parameters
        except ValidationError as error:
            raise ValueError(f"the values don't fit the rules:\n{problems(error)}") from None
        return self

    @cached_property
    def parameters(self) -> EditionParameters:
        model = RULE_SETS[self.rules][1]
        return model.model_validate({name: setting.value for name, setting in self.values.items()})

    @property
    def sentences(self) -> tuple[str, ...]:
        """Every policy sentence the values quote, once each."""
        return tuple(dict.fromkeys(setting.sentence for setting in self.values.values()))


class SettingsTable(Contract):
    editions: Mapping[str, EditionSettings]

    def latest(self, family: PolicyFamily) -> EditionSettings:
        """The latest reviewed edition of a family. Policy IDs end in their year, so the highest ID is the latest."""
        return self.editions[max(key for key, edition in self.editions.items() if edition.family is family)]

    @model_validator(mode="after")
    def _both_families(self) -> Self:
        if missing := set(PolicyFamily) - {edition.family for edition in self.editions.values()}:
            raise ValueError(f"no edition of the {' or '.join(sorted(missing))} family")
        return self


def load_settings_table(path: Path | str) -> SettingsTable:
    """Read and check the whole table. Raises `ConfigInvalid` before anything runs."""
    return load_toml(path, SettingsTable)
