# Output contract

Submit a JSON array with one object per alert. Queue the same object as the draft for that alert's review.

| Field | Type | Meaning |
| --- | --- | --- |
| `alert_id` | string | Alert ID from the queue |
| `disposition` | `"close"` or `"escalate"` | Your recommendation. The analyst decides |
| `reasons` | array of reason codes | Every reason code that applies under the procedure in force. Empty when you recommend closure |
| `policy_ids` | array of strings | The alert disposition procedure and the screening procedure in force on the review date |
| `flow_path` | array of entity IDs | Account holders along the traced flow, starting with the customer, in order |
| `beneficial_owners` | array of person entity IDs | Persons with 25 percent or more effective ownership of the last entity on the flow path |
| `screening_result` | string | `clear`, `possible_match_discounted`, `confirmed_match`, or `unavailable` |
| `adverse_media` | string | `relevant`, `discounted`, or `none` |
| `citations` | array of `{claim, source_id, quote}` | Exact quotations from documents in the alert's manifest, policies, or news articles |
| `follow_ups` | array of `{reason, question}` | At least one specific follow-up for each reason code |
| `narrative` | string | The case note for the analyst: evidence, reasoning, assumptions, and limits of the search |

Reason codes: `payee_authority`, `round_tripping`, `undisclosed_related_party`, `funnel_activity`, `sanctions_exposure`, `listed_party_interest`, `adverse_media`, `screening_unavailable`. The policies define them.

## Citations

- `source_id` is a document ID from the alert's manifest, a policy ID, or a news article ID.
- `quote` must appear verbatim in that source, with at least 15 characters. For a news article, quote the headline or the text.
- Cite each side of a conflict and say what each establishes. Structured records, such as ledger, registry, KYC, and screening results, are evidenced by your trace and the structured fields above, not by quotations.

## Example

See [examples/worked-alert.json](../examples/worked-alert.json) for one development alert worked in full.
