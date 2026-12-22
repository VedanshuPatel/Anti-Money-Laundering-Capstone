# Post once, resume by step, count attempts first

Three operations must not happen twice: posting a review, running a finished step, and using a screening attempt. Each has a key, and each is recorded in the journal before or with the action, because the bank service gives us no help: `POST /v1/reviews` creates a new review on every call, and the API can't list reviews by alert.

| Operation | Key | Where it is checked |
| --- | --- | --- |
| Posting a review | Run name and alert ID, stored with the draft's hash | **Before the post:** if the journal already has `post_started` for the key, we never post again. With no receipt, the alert is held for the operator (R-02). **After the post:** the returned `draft_hash` must equal ours, and the review is read back and must be `pending` |
| A pipeline step | Run name, alert ID and step | `save_step` writes the findings and the graph snapshot in one transaction. A restart begins after the last saved step and never reruns one |
| A screening attempt | Alert ID and normalized name | The attempt is written before the search is sent. An alert that is retried keeps its count (R-09) |
| A recorded model call | A hash of the prompt ID, version and hash, the output schema and the canonical input | Replay answers only an identical call |

The draft hash is the service's own: SHA-256 of the draft as JSON with sorted keys, compact separators and no ASCII escaping (`tools/runtime.py`).

A post is retried only if the connection was never made or the service returned an error. Any other silence is held for the operator (plan §9.2). `submissions.json` is rebuilt from the journal, written to a temporary file and renamed, so writing it again is harmless.

## Considered Options

- **Post again after a crash and accept a possible duplicate.** Rejected: `docs/API.md` says "Queue one review per completed draft", and an analyst would see two drafts for one alert.
- **Ask the service whether a review exists.** Not possible. The API has no such call.

## Consequences

- One process owns a run folder. The journal file stays locked while a run is open, so it can be read with another tool only after the run stops.
- A crash between the post and the receipt leaves one alert that only an operator can confirm. On dev that is `runtime.py pending`. On the holdout only the assessors can check.
- A step is the smallest unit of resume. Work inside an unfinished step is done again, except screening attempts, which are counted first.
- An attempt recorded just before a crash may never have been sent. It is still counted, so the limit can never be exceeded.
