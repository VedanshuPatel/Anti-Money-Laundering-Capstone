"""The signals an adapter and the resilience layer exchange. Neither ever leaves an adapter."""

from aml_agent.contracts import AmlAgentError


class RequestFailed(AmlAgentError):  # noqa: N818 - named like the errors of docs/contracts.md
    """One request got no usable answer: a timeout, a dropped connection, a 5xx or a rate limit. It may be retried."""

    def __init__(self, what: str, *, retry_after: float | None = None, counts: bool = True, retry: bool = True) -> None:
        self.retry_after = retry_after
        """Seconds the service asked us to wait, if it said."""
        self.counts = counts
        """Whether it counts toward the breaker (ADR 0003)."""
        self.retry = retry
        """Whether the request may be sent again. A review that may already be queued may not."""
        super().__init__(what)


class BreakerOpen(AmlAgentError):  # noqa: N818
    """Nothing was sent, or nothing more will be, because the dependency is down. The caller waits or fails over."""
