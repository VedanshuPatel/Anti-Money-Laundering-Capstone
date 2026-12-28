# One circuit breaker per dependency, including screening

Each dependency has its own breaker: the bank service's read and write calls, the screening search, and each model platform. A breaker opens after five failed requests in a row (`breaker.failures`) and probes every 30 seconds (`breaker.probe_seconds`). While one is open, no new alert starts and running calls wait, so a shared outage pauses the queue instead of escalating every alert (plan §1.1).

| Breaker | Counts as a failure | Probe | While open |
| --- | --- | --- | --- |
| Bank service | Timeout, dropped connection, 5xx | `GET /health` | Reads and posts wait |
| Screening | A search that could not reach the service or got no answer | `GET /health` | No search starts, so no attempt is used |
| Model, one per platform | Timeout, dropped connection, 5xx, rate limit, an unreadable model reply | One small call, the same as preflight's | Calls go to the other platform. If both are open, calls wait |

A refusal, a cut-off answer and invalid output never count: the platform answered.

An unreadable model reply (on either Bedrock or Foundry) does count. It has a success status, but its body is not a valid model message, such as a proxy's web page, truncated JSON, or an object missing required fields, so nothing shows that the model answered. This differs from the bank, where an unreadable body is retried but not counted (`docs/reliability-slo.md` §3): an open bank breaker pauses the queue, while an open model breaker sends calls to the other platform.

**Screening.** A `503 upstream_timeout` from the screening search never counts toward the breaker. It belongs to one name, and `POL-SCREEN-2026` §6 already says what to do: "Make at most three attempts in total for the same search. If the service still fails, record screening as unavailable". The breaker changes none of that. It never adds an attempt, never removes one already used, and never lets a party be called clear.

## Considered Options

- **No breaker on screening.** If the search endpoint could not be reached at all, every party on every alert would use up its attempts and every alert would escalate with `screening_unavailable`. On dev, 10 wrong escalations out of 31 benign alerts already fail the closure gate [Measured, plan §1.1].
- **Count `503 upstream_timeout` too.** Rejected. One name set to fail would pause screening for every alert.

## Consequences

- One call has four tries, fewer than the five failures that open a breaker. A call that has used its tries therefore sends one probe, and a failed probe opens the breaker. So an outage pauses the queue even with one call in flight.
- A search that could not be sent, because the connection was never made, does not count as one of the procedure's attempts (OP-48). The breaker opens after five in a row, so such tries can't go on without a pause.
- An unexpected error in a probe is raised to the calls that wait at that moment. The breaker stays open and the next probe runs 30 seconds later, so one such error can't keep it open for the rest of the run.
- A party whose attempts were used before the breaker opened stays `unavailable`, as §6 requires.
- Time with a breaker open counts toward the completion-time target and is shown separately on the operations page (plan §9.2).
