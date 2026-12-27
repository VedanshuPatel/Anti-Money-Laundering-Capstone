# Runbooks

One runbook per signal on the operations page. The signals, watch levels and first actions are those of `docs/plans/plan.md` §9.3. Each runbook says what the signal means, what to check and when to stop the run.

**Before you start**

- The operations page is `runs/<run name>/operations.html`. It is written after every alert and every 30 seconds between alerts, and an open page reloads itself. If its "Written" time is minutes old, the run has stopped.
- Alerts that need a person are in the first table, "Needs an operator". Each row names its runbook.
- The trace for one alert is `runs/<run name>/traces/<alert_id>.jsonl`. Polls, preflight and probes are in `none.jsonl`.
- `trace.html` and `submissions.html`, beside the operations page, show one alert at a time: pick it from the list, or open `trace.html#<alert_id>`. For a model call, the trace page shows the masked text that was sent. Neither page reloads itself.
- For a run made before these pages existed, `aml-agent pages runs/<run name>` writes them. The run must have stopped.
- On dev and fixtures, `python -m evals.audit_match runs/<run name> --state <state file>` checks that every call the service saw is in our trace.
- On dev and fixtures we hold the service's state file, so `python tools/runtime.py pending`, `audit` and `stats` work. On the holdout the assessors hold it. There we rely on our receipts and traces, and we ask the assessors.
- After the freeze only settings change. No runbook step changes code or a prompt during a run.
- Stopping the run is safe at any time. A restart with the same run name resumes every unfinished alert from its last finished step and never posts a draft twice.

---

## 1. A breaker is open

**Watch level:** open for over 2 minutes.

**What it means.** A dependency failed five requests in a row. Nothing is lost: the queue pauses and resumes by itself when a probe succeeds.

| Breaker | Check | Then |
| --- | --- | --- |
| Primary model platform | The platform's status page. The error in the last trace entries: a rate limit, an expired credential or a timeout | Calls are already going to the fallback. No action is needed unless the fallback opens too |
| Both model platforms | Credentials in the environment. Network from the run machine | Fix the cause. The queue resumes at the next successful probe. Watch the deadline |
| Bank service | `curl -fsS <service URL>/health` | On dev, restart the service with the same state file. On the holdout, tell the assessors |
| Screening | The same health check. Whether the failures are on every name or one | One name failing is not a breaker matter: see runbook 5 |

**Stop the run if** a credential is wrong. Fix it and restart with the same run name.

---

## 2. Completion time is high

**Watch level:** the 95th percentile of working time is over 10 minutes, or the queue time is over 45 minutes.

**What it means.** Working time is from `started` to a confirmed pending draft. Completion time also counts the wait before it, and has no watch level (OP-40).

1. Working time is high: look at "Work by agent" for the slow one. Then open the slowest alert's trace and sort the entries by duration. Look for repeated tries, or a call that went to the fallback after four timeouts.
2. Working time is fine and the queue time is high: look at pickup time. If waiting is most of it, check `run.workers` and whether a breaker was open.
3. A slow alert matters only if the queue will miss its 45 minutes.

**Stop the run if** nothing. Raise `run.workers`, up to 4, only between runs.

---

## 3. A draft has no confirmed receipt

**Watch level:** any.

**What it means.** A review was sent and we can't show it is pending. The system will not post it again (ADR 0004). The draft is in `submissions.json`, because it is the object we sent.

1. Read the alert's trace from `post_started` onward.
2. On dev, run `python tools/runtime.py pending` and look for the alert.
3. On the holdout, give the assessors the alert ID and our draft hash and ask whether a review is pending.
4. If no review exists, an operator runs that alert again in a fresh run folder with `queue.only` set to it. If one exists, nothing more is needed: the draft is already in `submissions.json`.

**Stop the run if** this happens on more than one alert in a row. It points to the service or the network, not the alert.

---

## 4. An alert has waited too long

**Watch level:** the oldest unfinished alert was first seen over 30 minutes ago. It may be waiting for a worker or in progress.

1. Check for an open breaker (runbook 1).
2. Check that workers are running: the page shows the alerts in progress and the last step each one finished.
3. Open the trace of the alert that has been in progress longest and find the step it is on.

**Stop the run if** no alert has finished a step in 10 minutes [Assumed] and no breaker is open. Restart with the same run name.

---

## 5. Screening is unavailable too often

**Watch level:** over 10% of the last 20 alerts. Dev has 1 in 52.

**What it means.** Searches are failing after their permitted attempts. Each of those alerts escalates.

1. Check whether the failures are for one name or many. The trace shows each attempt with its HTTP status.
2. One name: that is the procedure working (`POL-SCREEN-2026` §6). No action.
3. Many names: check the screening provider. If the breaker has not opened, the service is answering with errors, not failing to answer.
4. Never rerun an alert to "try again". Its attempts are used, and the service keeps its own count.

**Stop the run if** many names are failing and the provider confirms an outage. Every alert processed during the outage will escalate, which costs the false-alarm closure gate.

---

## 6. Too many alerts escalate on a failed check or a disagreement

**Watch level:** over 15% of the last 20 alerts.

**What it means.** Alerts are escalating because something could not be checked or two reads disagreed, not because a rule found a reason. The likely cause is new wording or a failing source.

1. List those alerts and read the failed check in each trace.
2. If one source keeps failing, treat it as an outage (runbooks 1 and 5).
3. If the reads disagree on documents of one kind, note the document type and the two readings. This is the main evidence for the error analysis.

**Stop the run if** a source is failing for every alert. Otherwise let it finish: after the freeze a reading problem can't be fixed during a run.

---

## 7. The escalation rate for a reason code has jumped

**Watch level:** a reason's rate in the last 20 alerts is at least double its rate before them. It is judged from the 40th finished alert, and only when 3 or more of the last 20 carry the reason.

1. Check the edition check's result in the traces: a changed or unexpected edition changes which rules run.
2. Check the policy text warning (runbook 11).
3. Read three of the alerts. Decide whether the data really changed or one rule is firing on something new.

**Stop the run if** the edition check reports an edition as new or changed for most alerts.

---

## 8. Cost per alert is high

**Watch level:** the average of the last 20 alerts is over USD 0.40.

1. Look at "Work by agent" for the costly one, then compare its tokens and tries across recent traces.
2. Look for repeated tries, both reads running on alerts that then escalate, or one very large document.
3. Check the fallback's share of calls: the two platforms price differently.
4. "Not known" means that no call has a price. Check that `[prices]` in `config/run.toml` names the models in use.

**Stop the run if** nothing. Cost is reported, and it is a business number for the client. It never justifies skipping a check.

---

## 9. Too many code-built notes

**Watch level:** over 5% of alerts.

**What it means.** The writer failed, or the reviewer rejected a draft twice. The disposition and reasons are unaffected. The note is plainer.

1. Read the reviewer's rejections, by check.
2. Quote failures point to the writer changing characters. Fact failures point to the writer adding a name, date or amount.
3. If the writer's call itself fails, treat it as a model problem (runbook 1).

**Stop the run if** nothing. The drafts are still valid.

---

## 10. An operational exception

**Watch level:** any.

**What it means.** An alert could not be investigated in the normal way. Its row under "Needs an operator" gives the reason:

| Reason | What happened | Then |
| --- | --- | --- |
| `review_date_out_of_range` | The review date is before 2025-01-01, so no procedure is in force (client, Q1) | Confirm the date. It has no entry in `submissions.json` (OP-49) |
| `queue_row_unreadable` | The service listed an alert whose row can't be read. The row names the fields | The alert is worked from its own record. Compare the row with `docs/API.md`. On the holdout, tell the assessors |
| `alert_failed` | The work on the alert ended in an error. The row names its type | It is tried once more. If it fails again it gets a draft that says it was not finished. Read the alert's trace |
| `bare_draft` | The alert's record or its saved steps could not be used, so its draft holds only the queue row | Investigate the alert by hand |
| `draft_failed` | Not even that draft could be posted | Restart with the same run name |

1. Read the log entry and the alert's trace.
2. `alert_failed` with the same error after a restart is a defect: record it and tell the team.

An alert that failed once and finished after a restart leaves the table.

---

## 11. Policy text differs from the reviewed text

**Watch level:** any warning at preflight or during a run.

1. Read which policy and which sentence. The warning quotes both versions.
2. If only spacing or other wording changed and every parameter sentence is still there, continue. The page keeps the flag.
3. If a parameter sentence changed or is gone, the edition check reports that edition as new or changed, and the alerts it governs are affected. They are worked with the reviewed numbers and flagged (OP-34).

**Stop the run if** this appears at preflight for an edition that governs most of the queue. The team decides before the first alert starts.

---

## 12. An alert changed after it was handled

**Watch level:** any.

**What it means.** The queue row for an alert we already handled is different now. The system never writes a second draft by itself (plan §4).

An alert that changed while it was unfinished is held with the reason `alert_changed`. Its saved findings are about the old alert, so nothing is posted. It has no entry in `submissions.json` until an operator runs it again.

1. Compare the stored queue row with the new one.
2. An operator decides whether to requeue the alert. If so, it runs in a fresh run folder with `queue.only` set to that alert.
