"""Run settings (plan §7, architecture §7), loaded once at start into typed models.

The file is TOML. An environment variable `AML_<SECTION>__<KEY>` overrides one setting; a nested key adds another
`__`, as in `AML_LLM__PRIMARY__MODEL`. Its value is read as a TOML value, so `4` is a number and `false` a boolean,
and anything that is not one is taken as text. Any problem raises `ConfigInvalid` naming the setting, never its value,
before anything runs. `llm` has no default in code: `config/run.toml` holds the team's choice (BD-01).
"""

import tomllib
from collections.abc import Mapping
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any, Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from aml_agent.contracts import ConfigInvalid
from aml_agent.contracts.base import NonEmpty
from aml_agent.observability.cost import Price

ENV_PREFIX = "AML_"
ENV_SEPARATOR = "__"

Positive = Annotated[int, Field(gt=0)]


class Settings(BaseModel):
    """Frozen, and an unknown setting is an error, so a misspelt key never passes silently."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class ServiceSettings(Settings):
    base_url: NonEmpty


RunName = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$")]
"""It names the run's folder, so it can't hold a path."""


ImageDigest = Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]
"""An image can't read its own digest, so the launch command passes it (ADR 0007)."""


class RunSection(Settings):
    name: RunName
    image_digest: ImageDigest | None = None
    workers: Annotated[int, Field(ge=1, le=4)] = 1
    deadline_minutes: Positive | None = None
    preflight: bool = True


class QueueSettings(Settings):
    poll_seconds: Annotated[float, Field(gt=0)] = 10
    stop_when_empty: bool = False
    only: tuple[NonEmpty, ...] | None = None
    """When set, only these alert IDs are run."""


class BreakerSettings(Settings):
    failures: Positive = 5
    probe_seconds: Annotated[float, Field(gt=0)] = 30


class LlmPlatform(StrEnum):
    BEDROCK = "bedrock"
    FOUNDRY = "foundry"


class EffortLevel(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    XHIGH = "xhigh"
    MAX = "max"


class ModelChoice(Settings):
    platform: LlmPlatform
    model: NonEmpty
    effort: EffortLevel | None = None


class LlmSettings(Settings):
    """One platform is the primary and the other the fallback (plan §7). Which is which is BD-01, in run.toml."""

    primary: ModelChoice
    fallback: ModelChoice

    @model_validator(mode="after")
    def _two_platforms(self) -> Self:
        if self.primary.platform == self.fallback.platform:
            raise ValueError("the primary and the fallback must be on different platforms")
        return self


class PriceSettings(Settings):
    """US dollars per million tokens."""

    input_usd: Annotated[Decimal, Field(ge=0)]
    output_usd: Annotated[Decimal, Field(ge=0)]


class RunSettings(Settings):
    service: ServiceSettings
    run: RunSection
    queue: QueueSettings = QueueSettings()
    breaker: BreakerSettings = BreakerSettings()
    llm: LlmSettings
    prices: Mapping[str, PriceSettings] = {}
    """By model name, so a model changed from the environment never keeps the price of another."""

    def price_by_platform(self) -> dict[str, Price]:
        """The price of each platform's model. A model with no price is left out, and its cost is not known."""
        return {
            choice.platform.value: Price(price.input_usd, price.output_usd)
            for choice in (self.llm.primary, self.llm.fallback)
            if (price := self.prices.get(choice.model)) is not None
        }


def _env_value(raw: str) -> object:
    try:
        return tomllib.loads(f"value = {raw}")["value"]
    except tomllib.TOMLDecodeError:
        return raw


def _apply_environment(data: dict[str, Any], environ: Mapping[str, str]) -> None:
    for name, raw in environ.items():
        if not name.startswith(ENV_PREFIX) or ENV_SEPARATOR not in name:
            continue
        *sections, key = name.removeprefix(ENV_PREFIX).lower().split(ENV_SEPARATOR)
        table = data
        for section in sections:
            nested = table.setdefault(section, {})
            if not isinstance(nested, dict):
                raise ConfigInvalid(f"{name} sets a key inside {section}, which is not a section")
            table = nested
        table[key] = _env_value(raw)


def _problems(error: ValidationError) -> str:
    lines = []
    for item in error.errors(include_input=False, include_url=False):
        where = ".".join(str(part) for part in item["loc"]) or "(the file)"
        lines.append(f"  {where}: {item['msg']}")
    return "\n".join(lines)


def load_run_settings(path: Path | str, environ: Mapping[str, str]) -> RunSettings:
    """Read the file, apply the environment overrides, and check every setting."""
    path = Path(path)
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigInvalid(f"Run settings file {path} was not found") from None
    except tomllib.TOMLDecodeError as error:
        raise ConfigInvalid(f"Run settings file {path} is not valid TOML: {error}") from None
    _apply_environment(data, environ)
    try:
        return RunSettings.model_validate(data)
    except ValidationError as error:
        raise ConfigInvalid(f"Run settings in {path} are invalid:\n{_problems(error)}") from None
