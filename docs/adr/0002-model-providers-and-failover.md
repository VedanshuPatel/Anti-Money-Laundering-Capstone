# Two model platforms, with failover

Models run on Amazon Bedrock and Microsoft Foundry. One platform is the primary and the other is the fallback, behind the single `ModelClient` interface. The team chose two platforms so that the model service is not a single point of failure during the unattended holdout run (plan §2.2, risk 4).

**How a call is routed**

1. A call goes to the primary and gets up to 4 tries there.
2. If it still fails, the same call goes to the fallback and gets its own 4 tries.
3. The next call starts at the primary again.
4. After five failed requests in a row the primary's breaker opens. Calls then go straight to the fallback, and a probe checks the primary every 30 seconds. When a probe succeeds, calls return to the primary.
5. If both breakers are open, the queue pauses and no draft is written until a probe succeeds.

Which platform is the primary, and which model each one serves, is build decision BD-01. It is taken in BP-11 and held in run settings, not in code or in a prompt file.

## Considered Options

- **One platform only.** Simpler. An outage on the day would stop every alert.
- **The SDK's own fallback between models.** Not used. A refusal is handled as a failed read and asked once more (plan §9.2), and provider errors are handled by our router, so there is one mechanism to reason about and one place that traces it.

## Consequences

- Every prompt is validated on both platforms in the live tier before the freeze.
- Each trace entry records the platform and the model that answered, and whether it was the fallback. The operations page shows the fallback's share of calls.
- The two platforms may price the same model differently, so cost per alert is worked out from the platform recorded in each trace entry.
- The two reads that must agree before a closure may be answered by different platforms. Both are recorded.
- BP-11 confirms the SDK client for each platform, the model IDs and support for schema-constrained output against the platform documentation when BD-01 is taken.
