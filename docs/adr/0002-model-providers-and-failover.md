# Two model platforms, with failover

Models run on Amazon Bedrock and Microsoft Foundry. One platform is the primary and the other is the fallback, behind the single `ModelClient` interface. The team chose two platforms so that the model service is not a single point of failure during the unattended holdout run (plan §2.2, risk 4).

**How a call is routed**

1. A call goes to the primary and gets up to 4 tries there.
2. If it still fails, the same call goes to the fallback and gets its own 4 tries.
3. If the primary refuses the call (`ModelRefused`), the same call is sent to the fallback without counting toward the primary's breaker. Cut-off answers (`ModelTruncated`) and invalid output (`ModelInvalidOutput`) stay on the primary and are handled as failed reads.
4. The next call starts at the primary again.
5. After five failed requests in a row the primary's breaker opens. Calls then go straight to the fallback, and a probe checks the primary every 30 seconds. When a probe succeeds, calls return to the primary.
6. If both breakers are open, the queue pauses and no draft is written until a probe succeeds.

Which platform is the primary, and which model each one serves, is build decision BD-01. It is held in run settings (`config/run.toml`), not in code or in a prompt file. **The answer (updated 2026-12-28):** the primary is Amazon Bedrock with Kimi K3.1 (`global.moonshotai.kimi-k3.1`, `effort = "max"`), and the fallback is Microsoft Foundry with Claude Sonnet 5.6 (`claude-sonnet-5-6`, `effort = "medium"`).

## Considered Options

- **One platform only.** Simpler. An outage on the day would stop every alert.
- **The SDK's own fallback between models.** Not used. Provider errors and primary refusals are routed by our `FailoverModelClient` (with refusals never counting toward the breaker), while cut-off and invalid answers are handled as failed reads and asked once more (plan §9.2), so there is one mechanism to reason about and one place that traces it.

## Consequences

- Every prompt is validated on both platforms in the live tier before the freeze.
- Each trace entry records the platform and the model that answered, and whether it was the fallback. The operations page shows the fallback's share of calls.
- The two platforms may price the same model differently, so cost per alert is worked out from the platform recorded in each trace entry.
- The two reads that must agree before a closure may be answered by different platforms. Both are recorded.
- Foundry is called through the Anthropic SDK and Bedrock through the Converse API of the AWS SDK. Both accept every output schema of contract version 1.1.0 (`tests/live/test_model_platforms.py`, 2026-12-22).
- The two models come from different makers. One fault is less likely to affect both, but the same prompt can be answered differently, so a prompt is not done until it passes on both.
