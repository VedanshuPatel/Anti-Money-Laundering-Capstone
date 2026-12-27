# Architecture: code structure

This document says how the code is laid out, which module may import which, and which patterns are used and why. The design itself is in `docs/plans/plan.md` §3, with the diagram in `docs/plans/diagrams/architecture.svg`. The shapes and interfaces are in `docs/contracts.md`.

**The design in one paragraph.** Fixed stages run in code for every alert. A policy engine in code decides. One model call reviews that decision and can only add to the note. Models also extract facts from documents and articles and write prose. Each alert has its own small graph, saved to a journal after every step so a restart can resume.

---

## 1. Repository layout

```text
src/aml_agent/
  contracts/      Pydantic shapes from plan §3.1, and CONTRACT_VERSION
  ports/          The five interfaces: ModelClient, BankGateway, Journal, TraceSink, Clock
  policy/         Edition check, settings table, rulings, decide(), one rule function per reason and edition,
                  and what a failed check does to the decision
  graph/          The case graph, its queries, snapshot and restore
  prompts/        Prompt registry and prompt assembly
  guardrails/     Input, output and behaviour checks
  resilience/     Retry with jitter, circuit breaker
  observability/  Trace entries, metrics, operations, trace and submissions pages, audit match
  agents/         flow, ownership, screening_media, documents, policy_review, case_writer, reviewer
  pipeline/       The step order for one alert, posting, the bank and model clients that trace every call, and the
                  model client that hides the bank's names and accounts
  runtime/        Poller, preflight, submissions writer, typed configuration
  adapters/
    model/        bedrock, foundry, failover, replay
    bank/         http
    store/        sqlite journal, jsonl trace
    fakes/        One in-memory fake per interface
  app.py          Composition root and command-line entry point
tests/
  unit/           One folder per package
  contract/       Schema snapshots and the shared suite per interface
evals/            Dev split, fixture worlds, eval harness, recordings, reports
repo_checks/      Import rule, dataset rule, dev wording, secret scan, image contents
config/
  prompts/        One file per prompt, and prompts.lock
  settings_table.toml   Numbers per policy edition, each beside its policy sentence
  rulings.toml          Client and team rulings, each with its source
  run.toml              Run settings
Dockerfile  .dockerignore  pyproject.toml  uv.lock
.github/          Workflows and CODEOWNERS
docs/  GLOSSARY.md  CHANGELOG.md
```

The kit's own files stay where they are and are never edited: `tools/`, `data/`, `feedback/`, `examples/`.

---

## 2. Layers and the import rule

Imports go one way: a package may import from packages in a lower layer and never from a higher one.

| Layer | Package | May import from our code |
| --- | --- | --- |
| 1 | `contracts` | Nothing |
| 2 | `ports` | `contracts` |
| 3 | `policy` | `contracts` only |
| 3 | `graph`, `prompts`, `guardrails` | `contracts` |
| 3 | `resilience`, `observability` | `contracts`, `ports` |
| 4 | `agents` | Layers 1 to 3 |
| 5 | `pipeline` | Layers 1 to 4 |
| 6 | `runtime` | Layers 1 to 5 |
| 7 | `adapters` | `contracts`, `ports`, `resilience` |
| 8 | `app.py` | Everything |

Four more rules:

- Only `app.py` and tests import `adapters`. Agents, the pipeline and the runtime see interfaces, never an adapter.
- `policy` imports nothing but `contracts`. The engine is a pure function: no service, no model, no clock.
- `httpx`, the model SDK and `sqlite3` are imported only under `adapters/`. `networkx` is imported only under `graph/`.
- Nothing under `src/` names `dataset.json`, `data/dev` or `feedback/`.

A test in `tests/contract/` parses every module's imports with the standard `ast` module and fails on a breach. It runs on every pull request.

---

## 3. Composition root

`app.py` is the only place that builds adapters and passes them in. It reads the typed configuration, builds one adapter per interface, wraps them, and hands them to the runtime.

```text
config  ->  app.py builds:
              Clock        SystemClock
              TraceSink    JsonlTraceSink
              Journal      SqliteJournal
              BankGateway  retry( breaker( HttpBankGateway ) )
              ModelClient  replay?( failover( retry(breaker(primary)), retry(breaker(fallback)) ) )
            ->  runtime.poller(pipeline(agents...))
```

Tests build the same objects with fakes. No module reads configuration or the environment by itself, and none holds a client in a module-level variable.

**Command line.** One entry point with two commands: `run` (work the queue, resuming any unfinished alert) and `preflight` (the checks only).

---

## 4. Patterns used, and why

A pattern is used only where it buys a seam we need or a test double we need.

| Pattern | Where | What it buys |
| --- | --- | --- |
| Adapter behind an interface | The five interfaces in `ports/` | The model platform, the bank service, storage and time can each be replaced by a fake in tests, and by another provider later (ADR 0001) |
| Strategy | `policy/`: one rule function per reason code and edition, held in a rule table | The edition in force selects the functions. Adding an edition adds functions and changes none. Rule functions from different tickets plug into the same table |
| Wrapper | Retry, breaker and replay around an adapter. The failover router around two model adapters | Reliability is added without touching the adapter or the agent. One retry layer, in one place |
| Repository | `Journal` | Every durable fact of a run sits behind one interface, with one writer. It is the only repository: nothing else is stored |
| Pipeline | `pipeline/` | The step order of plan §3.2 is written once, in code. Every mandatory check always runs |
| Registry | `prompts/` | Each prompt has an ID, a version and a hash, loaded from a file (ADR 0005) |
| Composition root with a small factory | `app.py` | Wiring lives in one file. The factory picks adapters from configuration |
| Write-ahead intent record | `mark_post_started` before a review is posted. `record_screening_attempt` before a search | After a crash we know what may already have happened, so we never post twice or search too often (ADR 0004) |
| Single writer | One task writes to the journal, fed by a queue | Parallel alerts can't interleave writes |

**Not used, on purpose**

| Not used | Why not |
| --- | --- |
| Agent framework | We need our own trace, headers and write controls, and no hidden tool calls (plan §12.4) |
| Dependency-injection framework | Passing arguments in `app.py` is enough for five interfaces |
| Unit of work, service layer | One store and one transaction per step. `save_step` already is the unit |
| Event bus, message broker, event sourcing | One process and one queue of alerts. The journal's step records are enough to resume |
| Rule classes or a rule engine | A rule is a function. A class hierarchy would hide which rules ran |
| ORM | A handful of tables, written by one task |
| Graph database | A case has at most 14 nodes on dev [Measured, plan §12.4]. A shared store adds a route for leaks between alerts |
| Plug-in system | Nothing is loaded at run time |

---

## 5. One alert through the modules

The steps are those of plan §3.2.

| Step | Module | Calls |
| --- | --- | --- |
| 1 | `runtime.poller` | `BankGateway.list_alerts`, `Journal.record_seen`, `mark_started` |
| 2 | `policy.editions` | `list_policies`, `get_policy` |
| 3 | `agents.flow`, `graph` | Transactions, accounts, ledger |
| 4a | `agents.ownership`, `graph` | Entities, relationships, KYC |
| 4b | `agents.documents` | `get_document`, `ModelClient`. After 4a, which finds the names to hide |
| 5a | `agents.screening_media` | `Journal.record_screening_attempt`, then `search_screening`. News search and articles, `ModelClient` |
| 5b | `agents.documents` | `ModelClient`, only when the funnel counts and the outflow hold |
| 6a | `policy.engine` | Nothing |
| 6b | `agents.policy_review` | `ModelClient` |
| 7 | `agents.documents`, `agents.screening_media` | `ModelClient`, only when the decision is to close |
| 8 | `agents.case_writer`, `agents.reviewer`, `guardrails` | `ModelClient` |
| 9 | `pipeline` | `Journal.mark_post_started`, `post_review`, `get_review`, `save_receipt`, `mark_receipt_confirmed` |
| 10 | `runtime.submissions` | `Journal.posted_drafts` |

`pipeline` saves each finished step with `Journal.save_step`, and writes a trace entry for every call through `TraceSink`.

---

## 6. Concurrency

The model is plan §4's, unchanged:

- One process, asyncio. The poller is one task. Each alert is one task, limited by a semaphore of `run.workers`.
- Inside an alert, Ownership and document reading run together, and the funnel comparison runs beside Screening.
- Every journal write goes through one writer task.
- A lock per normalized name keeps screening searches for one name one at a time.
- Nothing is shared between alerts: no graph, no cache, no prompt history.

---

## 7. Configuration

| File | Holds | How it changes |
| --- | --- | --- |
| `config/settings_table.toml` | One set of numbers per policy edition. Each value sits beside the exact policy sentence it came from (plan §5), and each edition names the rule set in `policy/rules.py` that covers it | By hand, in a reviewed PR |
| `config/rulings.toml` | Client and team rulings, such as the tie-break for equal transfers. Each names its source: a client answer, or an open point with its answer. The policy review agent receives the client's settled answers from here | In a reviewed PR |
| `config/run.toml` | Run settings from plan §7: service URL, run name, workers, deadline, poll interval, breaker numbers, the primary and fallback model, and each model's price | Per run, in the file or from the environment |
| `config/prompts/` | One file per prompt | In a reviewed PR with a version bump |

Rules:

- Configuration is loaded once, at start, into typed models. A missing or invalid value stops the run before the first alert.
- Environment variables override run settings, so the container takes the service URL as configuration (BRIEF §6). The name is `AML_<SECTION>__<KEY>`, with one more `__` for a nested key: `AML_SERVICE__BASE_URL`, `AML_LLM__PRIMARY__MODEL`. The value is read as a TOML value, and as text if it is not one. Any other variable is ignored.
- Secrets come from the environment only. They are never in a file, an image, a log or a trace.
- A setting whose open point is unanswered has no value and no default. Its ticket is not done until the point is answered.
- The run record stores a fingerprint of all three files, the policy text fingerprints and the build tag (plan §9.3).

**Prompts.** Each prompt is written in the ticket of the agent that uses it. ADR 0005 has the file format and the lock.

| Prompt ID | Used by | Written in |
| --- | --- | --- |
| `document_facts`, `document_second_read`, `funnel_activity` | Document and profile | BP-07 |
| `article_facts`, `article_second_read` | Screening and media | BP-08 |
| `policy_review`, `case_writer` | Policy review, Case writer | BP-09 |
| `quote_support` | Reviewer | BP-10 |
| `narrative_support` | Reviewer, for the final note and follow-up questions | BP-10 |
| `preflight` | Preflight and the model breaker's probe | BP-11 |

---

## 8. The case graph

BRIEF §4 asks for the schema in the architecture. It is plan §3.4's, held in `graph/`.

| Node | Key | Set by |
| --- | --- | --- |
| Company, Person | `entity_id` | Flow adds the ID only. Ownership sets the type and the name |
| Account | `account_id` | Flow |
| Address | Normalized text | Ownership |
| List entry | `entry_id` | Screening |
| Article | `article_id` | Screening and media |

| Edge | From → to | Carries |
| --- | --- | --- |
| `HOLDS` | Company or Person → Account | Source record |
| `TRANSFERRED_TO` | Account → Account | Transaction ID, date, amount, reference |
| `OWNS` | Company or Person → Company | Percentage |
| `DIRECTS` | Person → Company | Source record |
| `REGISTERED_AT` | Company → Address | Source record. The key ignores capitals, spacing and punctuation (OP-18) |
| `DECLARED_RELATED` | Company → Company or Person | Kept apart from registry facts |
| `DECLARED_OWNS`, `DECLARED_DIRECTS` | Person → Company | KYC-declared owners and directors, kept apart from registry facts |
| `CANDIDATE_HIT` | Company or Person → List entry | Score and each identifier comparison |
| `MENTIONED_IN` | Company or Person → Article | Relevance result |

Every edge records its endpoint, record ID, as-of date, retrieval time and the agent that asked. Computed edges list the edges they came from. An account also notes each span its ledger was read for and the records in it that could not be loaded, so a resumed alert does not read the ledger again. Graph queries serve tracing, effective ownership, beneficial owners, related parties and listed interest.

---

## 9. Run folder and container

```text
runs/<run name>/
  journal.sqlite        Alert status, steps, graph snapshots, attempts, receipts
  traces/<alert_id>.jsonl   `none.jsonl` holds the calls that belong to no alert
  submissions.json      Rebuilt from posted drafts
  operations.html       Written after every alert, and every 30 seconds between alerts
  trace.html            One alert's calls, step by step, with a list to pick the alert. Written with operations.html
  submissions.html      The entries of submissions.json, with the same list
  run.json              The run record
```

`runs/` and `.state/` are in `.gitignore`. Each run folder keeps every record retrieved and deletes nothing (`POL-RECORDS-2026`).

The container holds `src/` and `config/` only. `data/`, `feedback/`, `tests/` and `evals/` are excluded, so the deployed system can't open `dataset.json` or a label file. `runs/` is a mounted volume. ADR 0007 has the reasons.
