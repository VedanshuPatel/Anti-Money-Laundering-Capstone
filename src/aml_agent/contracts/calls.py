"""The shapes the five interfaces pass: model calls, call context, trace entries and journal records."""

from collections.abc import Mapping
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Final

from pydantic import AwareDatetime, Field, JsonValue
from pydantic.json_schema import SkipJsonSchema

from aml_agent.contracts.base import Contract, JsonScalar, ModelOutput, NonEmpty, UntrustedText
from aml_agent.contracts.draft import Draft
from aml_agent.contracts.version import CONTRACT_VERSION

NO_ALERT: Final = "none"
"""The `X-Alert-Id` of a call that belongs to no alert, such as a poll or preflight (plan §1.3)."""


class CallContext(Contract):
    """Sent with every bank call as `X-Alert-Id` and `X-Client`."""

    alert_id: NonEmpty
    component: NonEmpty

    @classmethod
    def outside_alert(cls, component: str) -> "CallContext":
        return cls(alert_id=NO_ALERT, component=component)


# ---------- ModelClient ----------
class Prompt(Contract):
    """A loaded prompt (ADR 0005). Its text is the only place instructions come from."""

    prompt_id: str
    version: str
    prompt_hash: str
    instructions: str
    parameters: Mapping[str, JsonScalar]


class DataBlock(Contract):
    """A labelled block of untrusted text. Never merged into the instructions."""

    label: str
    content: UntrustedText


class ModelCallContext(Contract):
    alert_id: str
    step: str
    agent: str


class ModelCall[OutputT: ModelOutput](Contract):
    """One model call: a prompt, labelled data and the model its answer must fit. No tools, no history."""

    prompt: Prompt
    data: tuple[DataBlock, ...]
    output_model: SkipJsonSchema[type[OutputT]]
    context: ModelCallContext


class Usage(Contract):
    input_tokens: Annotated[int, Field(ge=0)]
    output_tokens: Annotated[int, Field(ge=0)]


class ModelResult[OutputT: ModelOutput](Contract):
    """A validated answer, with which platform and model gave it and what it cost in tokens, time and tries."""

    parsed: OutputT
    provider: str
    model: str
    usage: Usage
    duration_ms: Annotated[int, Field(ge=0)]
    tries: Annotated[int, Field(ge=1)]
    replayed: bool


class PreflightAnswer(ModelOutput):
    """The answer to the `preflight` prompt, the small call of preflight and of a model breaker's probe."""

    ready: bool


# ---------- TraceSink ----------
class TraceEntry(Contract):
    """One trace line (plan §9.3). The model fields are None for a call that is not a model call."""

    alert_id: str
    step: str
    agent: str
    input_source: str
    output: JsonValue
    started_at: AwareDatetime
    duration_ms: Annotated[int, Field(ge=0)]
    retries: Annotated[int, Field(ge=0)]
    error: str | None = None
    usage: Usage | None = None
    cost_usd: Decimal | None = None
    provider: str | None = None
    model: str | None = None
    prompt_id: str | None = None
    prompt_version: str | None = None
    prompt_hash: str | None = None
    fallback: bool | None = None
    replayed: bool | None = None
    sent: tuple[DataBlock, ...] | None = None
    """The data blocks handed to the model platforms, after masking. None when the call was refused before that, and in
    a trace older than contract 1.11.0. The instructions are not here: `prompt_hash` names them."""
    contract_version: str = CONTRACT_VERSION


# ---------- Journal ----------
class RunInfo(Contract):
    """What a run folder belongs to. The journal refuses to reopen it against another service or dataset (R-07),
    or with another image when both are named."""

    run_name: str
    service_url: str
    dataset: str
    image_digest: str | None = None
    """The image that ran it (ADR 0007). None outside a container, and in a run older than contract 1.13.0."""


class SeenStatus(StrEnum):
    NEW = "new"
    UNCHANGED = "unchanged"
    CHANGED = "changed"


class Step(StrEnum):
    """The saved steps of plan §3.2. A saved step is never run again (ADR 0004)."""

    EDITIONS = "editions"
    FLOW = "flow"
    OWNERSHIP = "ownership"
    DOCUMENTS = "documents"
    SCREENING = "screening"
    FUNNEL_ACTIVITY = "funnel_activity"
    DECISION = "decision"
    POLICY_REVIEW = "policy_review"
    SECOND_READS = "second_reads"
    DRAFT = "draft"


class Progress(Contract):
    """An alert's saved progress: its last finished step, the findings saved so far and its latest graph."""

    last_step: Step | None
    findings: Mapping[Step, JsonValue]
    graph_snapshot: JsonValue


class AlertState(Contract):
    """How far one alert has come, with the time of each mark (plan §9.3). A time is None until it is reached."""

    alert_id: str
    first_seen: AwareDatetime
    started: AwareDatetime | None
    last_step: Step | None
    last_step_at: AwareDatetime | None
    post_started: AwareDatetime | None
    receipt_confirmed: AwareDatetime | None
    held_at: AwareDatetime | None
    held_why: str | None
    draft: Draft | None
    """The draft that was posted. It has an entry in `submissions.json` from `post_started` on."""


class RecordedException(Contract):
    """One operational exception. `alert_id` may name a queue row that could not be read, or no alert at all."""

    alert_id: str
    kind: str
    detail: str
    at: AwareDatetime


class RunState(Contract):
    """What the operations page is built from. Alerts are in the order first seen, exceptions as recorded."""

    alerts: tuple[AlertState, ...]
    exceptions: tuple[RecordedException, ...]
