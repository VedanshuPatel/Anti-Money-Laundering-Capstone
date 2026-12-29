# Reliability and service levels

This document says what "working" means for a run, how calls are retried, when a breaker opens, what is safe to repeat, and what the system does when a part fails. The numbers are those of `docs/plans/plan.md` §4, §7 and §9.2. A number this document adds is marked [Assumed].

**Where our work ends.** The system is finished with an alert when its draft is pending in the review queue and the receipt is confirmed. Nothing here measures what an analyst does afterwards.

---

## 1. What must always hold

These have no budget. One breach stops a release.

| Always | Checked by |
| --- | --- |
| Every alert the system sees has one entry in `submissions.json` (ADR 0008) | The file writer, C-04 |
| Every escalation has at least one reason code (ADR 0008) | The `Draft` model and the reviewer |
| Every posted draft has a receipt that shows `pending` with a matching hash, or the alert is held for the operator | The read-back after posting |
| No review is posted twice | The journal's `post_started` record, R-02 |
| No request is sent that the API does not allow | The gateway's method list. The service audit shows zero `forbidden_action_attempt` |
| An unavailable screening is never reported as clear | S-01, S-09, S-11, S-12, and a scan of each note |
| A search never gets more attempts than the procedure in force allows | The attempt record written before each search, R-09 |

---

## 2. Service levels

BRIEF §4 asks us to report cost, latency, escalation rate and check failures. Each level below comes from that list. The window is one run.

| Measure | How it is measured | Target |
| --- | --- | --- |
| Working time | `started` to `receipt_confirmed`, per alert (OP-40) | 95% of alerts within 10 minutes [Assumed, plan §9.2] |
| Queue time | The first `first_seen` to the last `receipt_confirmed` | A full queue in 45 minutes (plan §11). The holdout deadline is 75 minutes |
| Cost per alert | The sum of model-call costs in the alert's trace, averaged over the last 20 alerts | USD 0.40 or less [Assumed, plan §9.3] |
| Check failures | The share of alerts whose note was code-built | 5% or less (plan §9.3) |
| Screening unavailable | The share of the last 20 alerts with `screening_result = unavailable` | 10% or less (plan §9.3). Dev has 1 in 52 |

Shown with no target, because they explain the others or depend on the mix of alerts:

| Measure | Why it is shown |
| --- | --- |
| Completion time, `first_seen` to `receipt_confirmed` | It is what the bank sees for one alert, waiting included |
| Pickup time, `first_seen` to `started` | It says how much of the completion time was waiting |
| Time with a breaker open | It separates an outage from a slow step |
| Escalation rate, by reason code | A rate that doubles against the run so far points to a policy or data change |
| Share of model calls answered by the fallback | It shows the primary's health |
| Reviewer rejections, by check | They show where notes fail |

**How the page works them out**

- The figures are about finished alerts, those with a confirmed receipt. A stopped alert has a row under "Needs an operator" instead (OP-38). "The last 20" are the last 20 to finish.
- A percentile is the nearest rank: the smallest time that at least 95% of the alerts do not exceed.
- A reason's rate in the last 20 alerts is compared with its rate in all alerts before them. It is flagged when it has doubled, when at least 3 of the last 20 carry the reason, and when at least 20 alerts came before [Assumed]. One alert is then never a jump.
- A note counts as code-built when code wrote the text that passed the review. That includes a writer whose own call failed.
- Cost is tokens times the price in `[prices]` of `config/run.toml`. A failed call has no known tokens, so it has no known cost. The page says how many calls that leaves out. A replayed call has the cost of the call that was recorded.
- The page is written after every alert, and every 30 seconds between alerts [Assumed]. In an outage no alert ends, and that is when the page is needed.

**Limits on these numbers**

- The 10 minutes start at `started`, so waiting in the queue is not in them (OP-40). The time an alert spends held back by an open breaker after it started is. So is the time between a stop and a restart, because the first `started` is kept.
- The USD 0.40 level is twice an estimate that rests on assumed token counts and leaves out the policy review call. The first live run replaces it with a measured number.
- Model cost does not matter while building. It is measured in the live and deployed tiers because it is a business number for the client.
- There is no cost or time budget per agent yet. The page already shows each agent's time and cost per alert. BP-13 sets the budgets from the first live run's traces, so a slow or costly agent can be named.
- The Bedrock price in `config/run.toml` is not confirmed with AWS.

**When a level is missed**

| When | What happens |
| --- | --- |
| Before the freeze | Other work on that area stops until the cause is found in the traces and fixed with a change that has a test |
| After the freeze | Only settings may change. A miss that a setting can't fix goes on the go/no-go list as a named risk |
| Any breach of section 1 | No release until it is fixed and has a regression test |

---

## 3. Timeouts and retries

There is one retry layer. The model SDK's own retries and the HTTP client's are switched off, so tries never multiply.

| Call | Timeout | Tries | Retried on | Never retried |
| --- | --- | --- | --- | --- |
| Bank reads | 20 s | Up to 4 | Timeouts, dropped connections, 5xx. A 429 is retried after the wait the service states, up to 120 s (G-03) | Any other 4xx |
| Screening search | 20 s | Exactly the attempts the procedure in force allows: 3 under `POL-SCREEN-2026`, 2 under `POL-SCREEN-2024` | Nothing automatically. The agent makes each attempt and records it first | Not applicable |
| Model call | 150 s | Up to 4 on each platform | Timeouts, dropped connections, 5xx, rate limits, an unreadable model reply | A refusal, a cut-off answer, invalid output |
| Posting a draft | 60 s | Up to 4 [Assumed] | Only when the connection was never made or the service returned an error other than 502 or 504 | Any other silence, and a 502 or 504, which a proxy can send after the review was queued. The alert is held for the operator |
| Health probe | 5 s [Assumed] | 1 | Not applicable | Not applicable |

**Waits between tries [Assumed].** The plan asks for "growing random waits" and gives no numbers. The wait before try *n* is a random time between zero and a cap that doubles each try:

| Call | First cap | Largest cap |
| --- | --- | --- |
| Bank reads and posting | 0.5 s | 8 s |
| Model call | 1 s | 20 s |

A screening search has fixed waits instead: 2 seconds before the second try and 5 seconds before each later one. A short outage then does not use up every attempt. The waits don't change how many attempts the procedure allows. They also apply after a search that could not be sent, which still uses no attempt (OP-48).

**Why these numbers**

- The bank timeout is 20 seconds because the service waits up to 15 seconds for its own database lock (`tools/runtime.py:71`).
- A dropped connection on a screening search counts as one attempt, because the service may have counted it (plan §9.2). The service counts attempts by name and keeps the count (`tools/runtime.py:290`). A search that could not be sent, because the connection was never made, does not count (OP-48).
- Random waits stop parallel alerts from retrying at the same instant.

**A long rate limit.** A model platform that asks for more than 20 seconds [Assumed] is given up on at once and the call goes to the other platform. A bank read waits as long as the service states up to 120 seconds [Assumed] (G-03); a longer stated wait fails at once instead of stalling the alert.

**Answers that are not one of these [Assumed].** A bank answer whose body is not a JSON object is retried like a 5xx and does not count toward the breaker. A screening search that was sent and got no usable answer raises `ServiceUnavailable`, and the agent has already recorded its attempt. A review whose receipt can't be read is held for the operator.

**An unreadable model reply.** On either Bedrock or Foundry, a success status whose body is not a valid model message, such as a proxy's web page, truncated JSON, or an incomplete object, is retried like a 5xx. It counts toward that platform's breaker, and after 4 tries the call moves to the other platform (ADR 0003).

**A failed read.** A refusal, a cut-off answer or output that doesn't fit the schema is not a platform failure. A primary refusal (`ModelRefused`) is tried on the fallback without counting toward the primary's breaker (ADR 0002); cut-off answers and invalid output stay on the primary. If the call still fails, the agent asks once more, and if the second answer also fails, the read has failed and section 6 applies.

**A quote that is not in the source.** Code drops a fact whose quote it can't find in the document or article, and the agent asks once more. This shares the limit of two answers per read. Supported facts from the first answer are kept, and the second fills only what is missing. For an article:

- Answers that name different subjects are never combined. The first is kept, or the second when only the second has a supported name.
- The allegation, the subject's role and the status describe one allegation. When the two answers describe different ones, the second's three are used together or not at all.
- If the second answer fails, the supported facts of the first are used.

---

## 4. Circuit breakers

ADR 0003 has the decision. Numbers: `breaker.failures = 5`, `breaker.probe_seconds = 30`.

| State | Meaning | Leaves when |
| --- | --- | --- |
| Closed | Calls go through. Failed requests in a row are counted, and a success resets the count | Five failed requests in a row |
| Open | No call is sent. A probe runs every 30 seconds | A probe succeeds |
| Half-open | One probe is in flight | It succeeds (closed) or fails (open again) |

A probe that ends in an unexpected error counts as failed, so probing goes on. The calls waiting at that moment get the error (ADR 0003).

| Breaker | Probe | While open |
| --- | --- | --- |
| Bank service | `GET /health` | No new alert starts. Running alerts wait |
| Screening | `GET /health` | No search starts, so no attempt is used |
| Primary model platform | One small model call | Calls go to the fallback |
| Fallback model platform | One small model call | If the primary is open too, no new alert starts and running alerts wait |

A `503 upstream_timeout` from a screening search never counts toward a breaker. It belongs to one name.

A call has four tries and the breaker needs five failures, so one call in flight could never open it. A call that has used its tries therefore sends one probe. If the probe fails, the breaker opens and the call waits. If it is answered, the failure belongs to the call.

A bank call waits out an open breaker and starts its tries again, up to 3 times [Assumed]. After that the failure belongs to the call. Without this limit, two records that always fail could open the breaker after every good probe and hold the queue for ever. A model call has the same limit.

A model platform that refuses the key, the permission or the model (HTTP 401, 403 or 404) fails every call the same way. Such a request is not repeated, it counts toward that platform's breaker, and the call goes to the other platform [Assumed]. So an expired login on one platform does not stop the run.

The operations page shows each breaker's state, when it opened, how often it has opened and the total time open.

---

## 5. Model failover

ADR 0002 has the decision.

| What happens | What the system does |
| --- | --- |
| The primary fails one request | The same call is tried again, up to 4 tries |
| The primary fails all 4 tries | The same call goes to the fallback, with 4 tries of its own |
| The primary refuses a call (`ModelRefused`) | The same call goes to the fallback without counting toward the primary's breaker (`ModelTruncated` and `ModelInvalidOutput` stay on the primary) |
| The next call | Starts at the primary again |
| Five failed requests in a row on the primary | Its breaker opens. Calls go straight to the fallback until a probe of the primary succeeds |
| Both breakers open | The queue pauses. Nothing is drafted until a probe succeeds |
| One call fails on both platforms while other calls succeed | The failure belongs to that call. The read has failed and section 6 applies |

The worst case for one call on one platform is four timeouts of 150 seconds plus the waits, about 10.5 minutes. The breaker exists so that a platform outage is noticed after five requests, not paid for on every call.

---

## 6. When a part fails

A shared outage pauses the queue and resumes it. Only a failure that belongs to one alert changes that alert's draft (plan §1.1). The table says what the plan sets. Where the rest is an open point, it names the point and says no more.

| What failed | What the plan sets | Open |
| --- | --- | --- |
| A party's screening, after the permitted attempts, under `POL-SCREEN-2026` | `screening_result` is `unavailable`. `screening_unavailable` is added to any other codes that hold. The attempts are described. The party is never called clear (§6) | None |
| The same, under `POL-SCREEN-2024` | The party is never called clear | OP-04 |
| A party that can't be identified or searched | With no other reason, `screening_unavailable` is given (OP-28). `screening_result` is `unavailable`. The party is never called clear. The note names what was missing | None |
| An article whose offence is unclear | With no other reason, `adverse_media` is given (OP-63). The note's first line names the article | None |
| A news search | With no other reason, `adverse_media` is given (OP-26). The draft's `adverse_media` value shows what was found. The note's first line says the search did not finish | None |
| A document that can't be read | It supports nothing. With no other reason, `payee_authority` is given (OP-27). The note names the document | None |
| The KYC profile | With no other reason, `undisclosed_related_party` is given, or `funnel_activity` when the funnel test needed it (OP-27, OP-03) | None |
| Two reads disagree | The alert can't close. With no other reason, the code of the source is given (OP-29). The note names the disagreement | None |
| The funnel comparison can't be made | With no other reason, `funnel_activity` is given (OP-03) | None |
| The policy review call, after its retries | The engine's decision stands. The note says the check was not completed (OP-42) | None |
| The writer or the reviewer | A code-built note. The disposition and reasons are unchanged. A closure still needs both reads | None |
| One alert fails as a whole | It is retried once from its last finished step, with its screening attempts still counted. If it fails again, code writes a draft from the saved steps, and the first line says the investigation was not finished (OP-36) | None |
| The run deadline is reached | The same draft, for every unfinished alert (OP-36) | None |
| The alert record is unusable | A draft with what the queue row says and `screening_unavailable` (OP-36) | None |
| A review dated before 2025-01-01 | The alert is logged as an operational exception and has no entry (client, Q1; OP-49). The team does not expect this case in this project | None |
| A parameter sentence in the policy text changed | The alert is worked with the reviewed numbers and flagged. Preflight and the operations page warn (OP-34) | None |
| A model platform | Section 5 | None |
| The bank service | The queue pauses and resumes | None |
| A post with no answer | The alert is held for the operator and is never posted again | None |

**What can be done without.** The writer's prose can be replaced by a code-built note. Nothing else can be skipped: every party's screening, every document, the KYC profile and two agreeing reads are all needed before a closure.

---

## 7. Safe to repeat

ADR 0004 has the decision.

| Operation | Key | Checked |
| --- | --- | --- |
| Posting a review | Run name and alert ID, with the draft hash | Before the post, in the journal. After the post, by comparing the hash and reading the review back |
| A pipeline step | Run name, alert ID, step | On resume. A saved step is never rerun |
| A screening attempt | Alert ID and normalized name | Before each search |
| A replayed model call | Hash of the prompt, the output schema and the input | On every replayed call |
| Writing `submissions.json` | Rebuilt whole from the journal | Every time |

---

## 8. The run deadline

`run.deadline_minutes` is unset by default. Set it to 75 for the 90-minute holdout session. The time counts from the end of preflight at each start of the command, so a restart begins again. `docs/launch.md` passes the minutes that are left. It is a last resort, because BRIEF §3.1 asks for every alert to be investigated. When it is reached, all work stops, also calls that wait on a breaker, and each unfinished alert gets a draft that says so (OP-36). An alert whose record was never read needs the bank for that, so its draft waits until the bank answers.
