"""Every error our code raises (docs/contracts.md section 6).

Each interface raises only its own errors. An adapter turns every library exception into one of them, so no
caller imports httpx, a model SDK or sqlite3. Messages hold IDs and field names only, never case text.
"""


class AmlAgentError(Exception):
    """Base of every error our code raises."""


class GuardrailViolation(AmlAgentError):  # noqa: N818 - the name is fixed by docs/contracts.md
    """Code tried something a guardrail forbids. It is a bug: it is traced and it stops that alert."""


class ConfigInvalid(AmlAgentError):  # noqa: N818
    """Configuration is missing a required value or holds an invalid one. Raised before anything runs."""


# ---------- BankGateway ----------
class BankError(AmlAgentError):
    """Base of the errors `BankGateway` raises."""


class NotFound(BankError):  # noqa: N818
    """The service answered 404."""


class Forbidden(BankError):  # noqa: N818
    """The service answered 403."""


class BadRequest(BankError):  # noqa: N818
    """The service answered 400."""


class ServiceUnavailable(BankError):  # noqa: N818
    """A read still failed after the tries allowed, and the breaker is not open."""


class ScreeningTimeout(BankError):  # noqa: N818
    """`503 upstream_timeout` on a screening search. Never retried by the gateway: the agent counts it."""


class ScreeningNotSent(BankError):  # noqa: N818
    """A screening search could not be sent at all. Whether it counts as an attempt is OP-48."""


class PostUnconfirmed(BankError):  # noqa: N818
    """A review was sent and no answer came back. Never retried: the alert is held for the operator."""


class RecordInvalid(BankError):  # noqa: N818
    """A record is missing a required field or has a value that can't be read. It fails for that record only."""

    def __init__(self, record_type: str, record_id: str | None, fields: tuple[str, ...]) -> None:
        self.record_type = record_type
        self.record_id = record_id
        self.fields = fields
        problem = ", ".join(fields) if fields else "not an object"
        super().__init__(f"{record_type} {record_id or '(no ID)'} is invalid: {problem}")


# ---------- ModelClient ----------
class ModelError(AmlAgentError):
    """Base of the errors `ModelClient` raises."""


class ModelUnavailable(ModelError):  # noqa: N818
    """Timeouts, dropped connections, 5xx or rate limits persisted through every provider's tries."""


class ModelRefused(ModelError):  # noqa: N818
    """The model declined. The agent asks once more."""


class ModelTruncated(ModelError):  # noqa: N818
    """The answer was cut off. The agent asks once more."""


class ModelInvalidOutput(ModelError):  # noqa: N818
    """The answer did not fit the output model. The agent asks once more."""


class RecordingMissing(ModelError):  # noqa: N818
    """Replay mode, and no recording matches the call."""


# ---------- Journal ----------
class JournalError(AmlAgentError):
    """Base of the errors `Journal` raises."""


class RunMismatch(JournalError):  # noqa: N818
    """The run folder belongs to another service URL or dataset (R-07)."""


class JournalCorrupt(JournalError):  # noqa: N818
    """The journal can't be read."""
