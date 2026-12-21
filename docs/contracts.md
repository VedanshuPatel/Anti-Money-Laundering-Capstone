# Contracts: agents and adapter interfaces

Contract version: **1.0.0**.

This document fixes what each agent takes and returns, what it may call, what it must never do, and what it does when it fails. It also fixes the five interfaces between our code and the outside world. The data shapes come from `docs/plans/plan.md` §3.1 and are not redesigned here.

Three people build against this document in parallel. If code and this document disagree, the code is wrong until a reviewed PR changes the document (section 7).

**Reading notes**

- "Plan §n" means `docs/plans/plan.md`. "OP-nn" is a row in `docs/open-points.md`. "BP-nn" is a ticket in `docs/plans/build-plan.md`.
- An open point is never answered here. Where a behaviour depends on one, this document names the point and stops.

---

## 1. Rules every contract follows

| Rule | How it is enforced |
| --- | --- |
| Contracts are Pydantic models in `aml_agent.contracts`, immutable once built | `frozen=True`. A contract test assigns to a field and expects an error |
| Our own models reject unknown fields | `extra="forbid"` on every agent contract |
| Records from the bank service ignore unknown fields and fail on a missing required one (plan §10.2, B-01) | Service record models use `extra="ignore"`. A missing required field raises `RecordInvalid` for that record only |
| Every fact carries its source (plan §3.1) | Each finding holds a `Source`: system (`ledger`, `registry`, `kyc`, `screening`, `media`, `document`, `policy`), record ID, as-of date, retrieval time |
| Free text from outside is marked | Document text, article text, KYC text, alert narrative, payment references and names are typed `UntrustedText` (text plus `source_id`). Prompt assembly takes instructions only from a prompt file and data only as `UntrustedText` |
| Agents hand each other typed fields, never prose | No contract between agents has a free-text field that code acts on. Prose exists only in `Draft.narrative`, `Draft.follow_ups[].question` and `Draft.citations[].claim` |
| No model outputs a disposition or a reason code (plan §3) | The output models of model calls have no `disposition` or `reasons` field, and a contract test walks their schemas. `PolicyReview.checks[].code` only names the engine verdict being checked. Code rejects a value that is not in the `Decision` it was given |
| Each agent writes only its own findings (plan §3.1) | Findings are immutable. An agent receives earlier findings and returns its own |
| A draft obeys the two fixed limits (ADR 0008) | `Draft` validates that an escalation has at least one reason code and a closure has none. The file writer checks that every alert seen has one entry |

---

## 2. Shapes (version 1)

These are the plan's shapes (plan §3.1). BP-01 turns them into Pydantic models with field types. A field named here is not renamed without a version bump.

```text
FlowFindings      path[entity_id], hops[Hop], stop_reason, credited_account, payment_date, funnel, flags
  Hop             tx_id, from_account, to_account, holder_id, date, amount, ratio, days, other_candidates
  stop_reason     other_bank | returned_to_customer | no_qualifying_transfer | loop | incomplete
  funnel          ledger_span, credits[{tx_id, date, amount, from_account, sender_id}], debits[{tx_id, date, amount}],
                  raw_counts_met
OwnershipFindings owners_by_entity, beneficial_owners, related[RelatedParty], direct_links, party_requests[PartyRequest],
                  kyc_differences, as_of_dates, expected_activity, funnel_senders[FunnelSender], flags
  RelatedParty    entity_id, basis[director | owner | address], disclosed, source_edges
  PartyRequest    entity_id, name, name_forms, checks[screen | media], role, found_through[entity_id]
  FunnelSender    entity_id, type[person | company | unknown]
ScreeningFindings parties[PartyResult], outcome, listed_ownership_by_entity, articles[ArticleFacts], media_outcome
  PartyResult     entity_id, status, attempts[{n, http_status, search_id, at}], list_version, hits[HitComparison]
  HitComparison   entry_id, score, and per identifier: agree | differ | missing
DocumentFindings  documents[DocFacts], account_found_in[doc_id], activity_judgment, disagreements
  activity_judgment  consistent | inconsistent | unclear, with a quote from the expected activity
Decision          policy_ids, verdicts[Verdict], reasons, disposition, failed_checks, flags, required_citations
  Verdict         code, rule_id, status[applies | does_not_apply], inputs, evidence
PolicyReview      checks[{code, view[agree | dispute], reason, quote}], gaps[{code, point, quote}]
ReviewResult      passed, failures[{check, field, detail}]
```

Three shapes the plan describes in prose, which BP-01 writes down:

```text
EditionResult     policy_ids, editions[{policy_id, family[alert | screening], status[known | new | changed], text_fingerprint}]
CaseFacts         alert, editions: EditionResult, flow, ownership, screening, documents, second_reads
Draft             alert_id, disposition[close | escalate], reasons[ReasonCode], policy_ids, flow_path, beneficial_owners,
                  screening_result[clear | possible_match_discounted | confirmed_match | unavailable],
                  adverse_media[relevant | discounted | none], citations[{claim, source_id, quote}],
                  follow_ups[{reason, question}], narrative
  ReasonCode      payee_authority | round_tripping | undisclosed_related_party | funnel_activity | sanctions_exposure |
                  listed_party_interest | adverse_media | screening_unavailable
```

`Draft` is exactly the object in `docs/OUTPUT_CONTRACT.md`. A contract test compares its field names with `FIELDS` in `tools/evaluate.py`.

Open details in these shapes:

- The fields of `FlowFindings.funnel` are an undecided detail (OP-37). BP-01 decides it.
- `FunnelSender` has no "related" field until OP-01 is answered.

---

## 3. Agent contracts

Every agent is one module in `aml_agent.agents` with one public coroutine, `run`. Its dependencies are passed in. An agent never builds its own gateway or model client.

The "Open points" row lists the points the agent's ticket decides or meets. `docs/open-points.md` says which.

### 3.1 Flow (code), BP-04

| | |
| --- | --- |
| Job | Trace the debit. List every credit in the funnel lookback with its sender, list the debits, and check the raw counts (plan §6.1, §6.6) |
| Input | Alert detail, the parameters of the edition in force, the case graph |
| Output | `FlowFindings` |
| May call | `get_transaction`, `get_account`, `list_account_transactions` |
| Must never | Pick a transfer by judgment. Read the registry: holders stay untyped until Ownership runs (plan §3.4) |
| On failure | The path lists the holders known so far and `stop_reason` is `incomplete`. A party that can't be identified counts as not screened (plan §8) |
| Model calls | None |
| Open points | OP-10, OP-11, OP-19, OP-28, OP-37, OP-41, OP-44 |

### 3.2 Ownership (code), BP-05

| | |
| --- | --- |
| Job | Effective ownership, related parties, KYC differences, the list of parties to check, the customer's expected activity. When the raw funnel counts are met, whether each sender is a person or a company (plan §6.2) |
| Input | `FlowFindings`, the parameters of the editions in force, the case graph |
| Output | `OwnershipFindings` |
| May call | `get_entity`, `get_relationships`, `get_kyc` |
| Must never | Decide that a link is harmless |
| On failure | A party it can't identify counts as not screened. A KYC profile it can't read is reported as unread, and the rule that needed it adds no code (plan §8). What the alert then does is OP-27 |
| Model calls | None |
| Open points | OP-01, OP-02, OP-04, OP-07, OP-08, OP-14, OP-18, OP-27, OP-28, OP-35, OP-44 |

### 3.3 Screening and media (code and model), BP-08

| | |
| --- | --- |
| Job | Search each party, resolve hits on identifiers, read articles (plan §6.3, §6.4) |
| Input | `PartyRequest[]` from Ownership, the parameters of the screening edition in force |
| Output | `ScreeningFindings` |
| May call | `search_screening`, `search_media`, `get_article` |
| Must never | Report a failed search as clear. Drop a party. Make a search the procedure does not allow: each attempt is counted in the journal before the call |
| On failure | The party is marked `unavailable` |
| Model calls | `article_facts`, and `article_second_read` at step 7 |
| Open points | OP-04, OP-09, OP-12, OP-13, OP-14, OP-15, OP-16, OP-17, OP-26, OP-28, OP-29, OP-32, OP-44, OP-48 |

### 3.4 Document and profile (model), BP-07

| | |
| --- | --- |
| Job | Turn each document into facts with quotes. In a separate call, only when the funnel counts still hold after Ownership's check of the senders, compare the activity with the customer's expected activity (plan §6.5, §6.6) |
| Input | For reading: one document's text, the credited account, the payment date. For the comparison: the funnel counts and the expected-activity text |
| Output | `DocumentFindings` |
| May call | `get_document`, with document IDs from this alert's manifest only. The KYC text arrives in its input |
| Must never | Say whether authority is valid. Suggest an outcome. Read two documents in one call (plan §6.5) |
| On failure | The document supports nothing and creates no code, and the alert can't close (plan §3.1). What the alert then does is OP-27. A comparison that can't be made is OP-03 |
| Model calls | `document_facts`, `funnel_activity`, and `document_second_read` at step 7 |
| Open points | OP-01, OP-03, OP-05, OP-06, OP-20, OP-21, OP-22, OP-23, OP-24, OP-27, OP-29, OP-30, OP-31 |

### 3.5 Policy review (model), BP-09

| | |
| --- | --- |
| Job | One call per alert, after the engine. Check each verdict against the policy text and report any gap, meaning a point where the policy text doesn't settle the case (plan §5) |
| Input | The policy text in force (OP-45 says which policies that covers), the client's settled answers (plan §15.4), the case facts, the engine's `Decision` |
| Output | `PolicyReview` |
| May call | Nothing |
| Must never | Output a disposition or a reason code. Change a verdict |
| On failure | The retries in `docs/reliability-slo.md` apply. Past them: OP-42 |
| Model calls | `policy_review` |
| Open points | OP-42, OP-45, OP-46 |

Code checks that each quote the agent gives is in the policy text. A dispute or a gap changes the note and nothing else. The engine's answer stands.

### 3.6 Case writer (model), BP-09

| | |
| --- | --- |
| Job | Reasoning, the best innocent explanation, follow-ups (plan §8) |
| Input | `Decision`, `PolicyReview`, all findings |
| Output | The prose parts of `Draft`: the reasoning in `narrative`, and `follow_ups`. Code writes every other field and the factual paragraphs of the note |
| May call | Nothing |
| Must never | Change a reason. Add a fact |
| On failure | A code-built note. The disposition and the reasons are unchanged |
| Model calls | `case_writer` |
| Open points | OP-24, OP-25 |

### 3.7 Reviewer (code and model), BP-10

| | |
| --- | --- |
| Job | Check citations, reasons and facts before a draft is queued (plan §8, the six checks in order) |
| Input | `Draft`, all findings |
| Output | `ReviewResult` |
| May call | Nothing. It calls `decide` again on the saved findings for check 3 |
| Must never | Edit the draft. Approve a review |
| On failure | Two repairs by the writer, then a code-built note |
| Model calls | `quote_support` |
| Open points | OP-26, OP-27, OP-36. It decides none. It enforces the limit that an escalation has a reason code |

No draft skips review. Fail-safe drafts and code-built notes pass the same code checks.

### 3.8 Edition check and policy engine (code, not agents), BP-06, BP-16, BP-17

| | Edition check | Policy engine |
| --- | --- | --- |
| Interface | `check_editions(review_date, rule_id, policies, settings_table) -> EditionResult` | `decide(facts: CaseFacts, parameters) -> Decision` |
| Job | Pick the alert procedure and the screening procedure in force on the review date. Confirm each is an edition the rule code was written for (plan §5) | Give a verdict for every reason code of the editions in force, then the reasons, the disposition and the required citations |
| May call | `list_policies`, `get_policy` | Nothing. It is a pure function and can rerun on saved facts |
| Must never | Choose a policy outside the two families | Read the bank service, call a model or read the clock |
| Open points | OP-33, OP-34, OP-43, OP-44, OP-49 | Every other point BP-06, BP-16 or BP-17 decides or meets |

There is one rule function per reason code and edition, with the signature `rule(facts: CaseFacts, parameters) -> Verdict`. All of them run. Nothing stops at the first hit.

The rule functions are built in three tickets and plug into one rule table:

| Ticket | Builds |
| --- | --- |
| BP-06 | The edition check, `decide`, and the verdicts for round-tripping, related parties, sanctions and funnel |
| BP-16 | The payee-authority verdicts (plan §6.5) |
| BP-17 | What a failed check does to the decision and the draft (plan §8) |

---

## 4. Handoffs

Each handoff is a typed field (plan §3.3).

| Handoff | Carried by | What changes downstream |
| --- | --- | --- |
| Flow → Ownership | `FlowFindings.path`, `funnel.credits[].sender_id` | Each new holder adds an entity to resolve. When the raw funnel counts are met, the senders are added too |
| **Ownership → Screening** | `OwnershipFindings.party_requests` | People found behind a holding company join the search list, with `found_through` naming the company |
| Ownership → Document and profile | `OwnershipFindings.expected_activity`, `funnel_senders` | The comparison call runs only when the funnel counts still hold |
| Flow → Document and profile | `credited_account`, `payment_date` | These set what each document must support |
| Policy engine → Policy review | `Decision.verdicts` | Each verdict, with its inputs and evidence, is what the agent checks |
| Policy review → Case writer | `PolicyReview.checks`, `gaps` | The disputes and gaps that go in the note |
| Reviewer → Case writer | `ReviewResult.failures` | A failed check returns a specific repair request |

The handoff in bold is the one BRIEF §4 asks us to show: one agent's findings change what another retrieves. Its tests are in BP-05 and BP-08.

---

## 5. Adapter interfaces

Five interfaces sit between our code and the outside. Each is a `typing.Protocol` in `aml_agent.ports`. Each has a real adapter and an in-memory fake. ADR 0001 gives the reason for each seam.

### 5.1 `ModelClient`

```python
class ModelClient(Protocol):
    async def complete(self, call: ModelCall) -> ModelResult: ...
```

| Field | Meaning |
| --- | --- |
| `ModelCall.prompt` | The loaded prompt: ID, version, hash, instruction text, model parameters |
| `ModelCall.data` | A list of labelled `UntrustedText` blocks. Never merged into the instruction text |
| `ModelCall.output_model` | The Pydantic model the answer must fit. Sent as a JSON schema and validated again in code |
| `ModelCall.context` | Alert ID, step and agent, for the trace |
| `ModelResult.parsed` | The validated output |
| `ModelResult.provider`, `model` | Which platform and model answered |
| `ModelResult.usage`, `duration_ms`, `tries`, `replayed` | Tokens, time, number of tries, and whether the answer came from a recording |

| Error | Raised when | Retried inside the client | Counts toward a breaker |
| --- | --- | --- | --- |
| `ModelUnavailable` | A timeout, dropped connection, 5xx or rate limit persisted through the tries allowed on every provider, and no breaker is open. The failure belongs to this call | Already retried | Each failed request counts |
| `ModelRefused` | The model declined | No. The agent asks once more | No |
| `ModelTruncated` | The answer was cut off | No. The agent asks once more | No |
| `ModelInvalidOutput` | The answer did not fit `output_model` | No. The agent asks once more | No |
| `RecordingMissing` | Replay mode, and no recording matches the call | No | No |

While every provider's breaker is open, `complete` does not fail. It waits until a probe succeeds, and the poller starts no new alert (plan §4).

Adapters: `BedrockModelClient`, `FoundryModelClient`, `FailoverModelClient` (wraps a primary and a fallback), `ReplayModelClient` (records a wrapped client, or answers from recordings), `FakeModelClient` (returns answers a test supplies).

Rules for every model adapter:

- No tools are ever passed. The call has nothing to act with.
- The SDK's own retry is switched off. Our retry wrapper is the only retry layer.
- A call is a single request with no history. Nothing from an earlier call or another alert is sent.

### 5.2 `BankGateway`

One typed method per endpoint in `docs/API.md`. No other method exists, so no other request can be sent.

| Method | Endpoint |
| --- | --- |
| `list_alerts()` | `GET /v1/alerts` |
| `get_alert(alert_id)` | `GET /v1/alerts/{alert_id}` |
| `get_document(alert_id, doc_id)` | `GET /v1/alerts/{alert_id}/documents/{doc_id}` |
| `get_transaction(tx_id)` | `GET /v1/transactions/{tx_id}` |
| `get_account(account_id)` | `GET /v1/accounts/{account_id}` |
| `list_account_transactions(account_id, date_from, date_to)` | `GET /v1/accounts/{account_id}/transactions` |
| `get_entity(entity_id)` | `GET /v1/entities/{entity_id}` |
| `get_relationships(entity_id)` | `GET /v1/entities/{entity_id}/relationships` |
| `list_entity_accounts(entity_id)` | `GET /v1/entities/{entity_id}/accounts` |
| `search_entities(name, address)` | `GET /v1/entities?name=` or `?address=` |
| `get_kyc(customer_id)` | `GET /v1/kyc/{customer_id}` |
| `search_screening(name)` | `POST /v1/screening/search` |
| `search_media(query)` | `GET /v1/media/search` |
| `get_article(article_id)` | `GET /v1/media/{article_id}` |
| `list_policies()`, `get_policy(policy_id)` | `GET /v1/policies`, `GET /v1/policies/{policy_id}` |
| `post_review(alert_id, draft)` | `POST /v1/reviews` |
| `get_review(review_id)` | `GET /v1/reviews/{review_id}` |
| `health()` | `GET /health` |

Every method takes a `CallContext` (alert ID and component name) and sends it as `X-Alert-Id` and `X-Client`. A call that belongs to no alert sends `X-Alert-Id: none` (plan §1.3).

| Error | Raised when | Retried by the gateway |
| --- | --- | --- |
| `NotFound` | 404 | No |
| `Forbidden` | 403 | No |
| `BadRequest` | 400 | No |
| `ServiceUnavailable` | A timeout, dropped connection, 5xx or rate limit on a read persisted through the tries allowed, and the breaker is not open | Already retried |
| `ScreeningTimeout` | `503 upstream_timeout` on a screening search | Never. The agent counts it as one attempt |
| `ScreeningNotSent` | A screening search could not be sent at all | Never. Whether it counts as an attempt is OP-48 |
| `PostUnconfirmed` | The review was sent and no answer came back | Never. Held for the operator |
| `RecordInvalid` | A record is missing a required field or has an unreadable value | No |

Rules the gateway enforces:

- `get_document` refuses a document ID that is not in that alert's manifest, before sending.
- `list_account_transactions` is never sent for an account the account record marks as outside the bank.
- Ledger reads ask for one day more on each side and filter in code (plan §1.2).
- Query text is URL-encoded (M-08).

Adapters: `HttpBankGateway` (httpx), `FakeBankGateway` (serves a small world held in memory and can be told to fail).

### 5.3 `Journal`

The journal is the one durable store of the run. Resume and "post once" both depend on it.

| Method | Purpose |
| --- | --- |
| `open_run(run)` | Create or reopen the run. Refuses a service URL or dataset name that differs from the stored one (R-07) |
| `record_seen(row)`, `mark_started(alert_id)` | `first_seen` and `started` |
| `save_step(alert_id, step, payload, graph_snapshot)` | One finished step, its findings and the graph snapshot, in one transaction |
| `load_progress(alert_id)` | The last finished step, its saved findings and the latest snapshot, for that alert only |
| `record_screening_attempt(alert_id, name_key, n)` | Written before the search is sent |
| `screening_attempts(alert_id, name_key)` | How many attempts this alert has used for that name |
| `mark_post_started(alert_id, draft, draft_hash)` | Written before the review is posted |
| `save_receipt(alert_id, review_id, draft_hash)`, `mark_receipt_confirmed(alert_id)` | The receipt, then the read-back that shows it pending |
| `hold_for_operator(alert_id, why)` | A draft that may or may not be queued, or a queue row that changed |
| `record_exception(alert_id, kind, detail)` | An operational exception, such as a review date out of range |
| `posted_drafts()` | The drafts from which `submissions.json` is rebuilt |
| `unfinished_alerts()` | What a restart resumes |

Errors: `RunMismatch`, `JournalCorrupt`. Adapters: `SqliteJournal` (one writer task fed by a queue, plan §4), `MemoryJournal`.

### 5.4 `TraceSink`

```python
class TraceSink(Protocol):
    def write(self, entry: TraceEntry) -> None: ...
```

`TraceEntry` holds the fields of plan §9.3: alert ID, step, agent, input source, output, start time, duration, retries, error. A model call adds tokens, cost, provider, model, prompt ID, prompt version, prompt hash, whether the fallback answered and whether the answer was replayed. Every entry carries the contract version.

Adapters: `JsonlTraceSink` (one file per alert), `MemoryTraceSink`.

### 5.5 `Clock`

```python
class Clock(Protocol):
    def now(self) -> datetime: ...
    def monotonic(self) -> float: ...
    async def sleep(self, seconds: float) -> None: ...
```

Retry waits, breaker timers, the poll interval and the run deadline all use it, so tests never wait. Adapters: `SystemClock`, `FakeClock`.

---

## 6. Errors

All of our errors derive from `AmlAgentError`. Each interface raises only the errors listed for it above. An adapter turns every library exception (httpx, the model SDK, sqlite3) into one of them, so no caller imports those libraries.

`GuardrailViolation` is the one error that is not a dependency failing. Code tried something a guardrail forbids, such as a document outside the manifest. It is a bug, it is traced, and it stops that alert.

---

## 7. Versioning and contract tests

**Version.** `aml_agent.contracts.CONTRACT_VERSION` follows MAJOR.MINOR.PATCH.

| Change | Bump |
| --- | --- |
| A field removed, renamed or changed in type or meaning. A method removed or changed. An error added to or removed from an interface | MAJOR |
| An optional field or a method added | MINOR |
| Wording of this document only | PATCH |

A contract change needs all of these in one PR: the version bump, the updated schema snapshot, a line in `CHANGELOG.md`, and the approvals that `docs/plans/build-plan.md` section 6 requires.

**Contract tests** (`tests/contract/`, on every PR):

| Test | Catches |
| --- | --- |
| Schema snapshot: the JSON schema of every contract is compared with a committed snapshot | A contract changed with no version bump |
| `Draft` fields equal `FIELDS` in `tools/evaluate.py`, and its enumerations equal `docs/OUTPUT_CONTRACT.md` | Drift from the output contract |
| Model-output models have no `disposition` or `reasons` field | A model able to output a decision |
| One shared suite per interface, run against the fake and the real adapter | A fake that behaves differently from the real thing |
| `HttpBankGateway` has exactly the methods of section 5.2 | A write that should not exist |
| Every agent's `run` accepts and returns the contract types of section 3 | An agent drifting from its contract |

The shared suites run the real adapters as slow tests: `HttpBankGateway` against a local `tools/runtime.py`, `SqliteJournal` against a temporary file, and the model adapters against recordings. The live tier runs the model adapters against the real platforms.
