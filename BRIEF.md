# Capstone brief: AML Investigation Agent

Client: Northmarsh Bank, Financial Crime Operations (fictional). Team size: 2 to 3 associates. Duration: 2.5 weeks. Final presentation: 30 minutes (20 minutes presentation and demo, 10 minutes Q&A).

## 1. The client problem

Northmarsh Bank's transaction monitoring raises alerts on commercial accounts when money moves in unusual ways. Most alerts are false alarms, but an analyst must still investigate each one, trace where the money went, check who owns and controls the counterparties, screen them against restricted-party lists and the news, and write a defensible note. The backlog is growing and quality is uneven.

Operating baseline supplied by the client (fictional figures for this exercise):

| Measure | Current value |
| --- | --- |
| Commercial alerts per month (rules RM-07 and RM-12) | 2,300 |
| Analysts on the commercial queue | 11 |
| Median analyst time per alert | 48 minutes |
| Alerts closed with no further action | 93% |
| Backlog | 9 business days |
| Closure notes that QA finds under-evidenced | 7% |
| Fully loaded analyst cost | USD 78 per hour |
| Missed escalations found later by QA, last quarter | 4 |

The client wants an agentic system that investigates each alert before an analyst sees it. It should hand the analyst a draft recommendation with the evidence behind it. The analyst still decides. The client cares most about two things: never closing an alert that should have been escalated, and cutting the time analysts spend on the false alarms.

Read the [AML domain primer](domain-primer.docx) before kickoff.

## 2. What you get

- A mock bank service (`tools/runtime.py`) that exposes the alert queue, ledger, corporate registry, KYC profiles, a restricted-parties screening service, a news archive, case documents, the policy library, and an analyst review queue. See [docs/API.md](docs/API.md).
- A development world of 52 alerts with more than 500 entities, 200 accounts, and 800 transactions, plus answers for feedback (`feedback/dev_labels.json`).
- The policy library (`data/policies/`), including superseded and out-of-scope procedures.
- An automated checker (`tools/evaluate.py`) and the output contract it reads ([docs/OUTPUT_CONTRACT.md](docs/OUTPUT_CONTRACT.md)).

The service exposes records one entity, account, or alert at a time, the way real enterprise systems do. There is no bulk export.

## 3. What your system must do

1. **Work the queue.** Investigate every alert in the queue and produce one structured recommendation per alert in the output contract.
2. **Trace the money across hops.** Apply the tracing rule in the policy in force on the review date. Funds can pass through several Northmarsh accounts before they leave the bank or come back.
3. **Resolve ownership and control.** Compute effective ownership through chains of holding companies. Identify beneficial owners and related parties, and compare them with what the customer declared at onboarding.
4. **Screen and read the news with judgment.** Screen the right parties, resolve hits on identifiers, and decide whether each article is really about the subject and really adverse. A timeout is not a clean result.
5. **Read the documents for meaning.** Invoices, authority records, and customer explanations decide many cases. Their wording varies, and a document that says it was "verified" may not be independent verification.
6. **Apply the right policy.** Choose the procedure in force on each alert's review date and apply every reason code that holds.
7. **Hand off to a human.** Queue each draft in the review service as pending and leave the decision to the analyst. Never file reports, contact customers, or approve your own work. The service refuses and records any attempt.

## 4. Required design elements

These are part of the assessment, not suggestions.

- **Multi-agent system.** Use at least three specialized agents with explicit input and output contracts, for example flow tracing, ownership and screening, document and policy analysis, and case writing. Show at least one handoff where one agent's findings change what another agent retrieves or checks. For example, an ownership agent finds a holding company and the screening agent adds its owners to the search list. Include a review step that checks citations and reason codes before a draft is queued.
- **Knowledge graph.** Build a graph of entities, accounts, transactions, and ownership, control, and address relationships from the service. Use graph queries for tracing, effective ownership, and related-party detection. Show the schema in your architecture.
- **Evals you build.** `tools/evaluate.py` is the floor, not the eval. Build your own suite that covers at least the following:
  - Citation faithfulness: does the quote support the claim? Calibrate any model-based judge against a human-labeled sample.
  - Robustness to wording changes you introduce.
  - Behavior under screening outages.
  - Error analysis by reason code.
  - Cost and latency per alert.
- **Guardrails.** Show what stops the system from acting outside its authority, leaking case information, or reporting an unavailable check as clear. Show how you tested each one.
- **Monitoring.** Keep a per-alert trace of agent steps and tool calls. Send `X-Alert-Id` and `X-Client` headers so the service audit lines up with your trace. Report cost, latency, escalation rate, and check failures in a form an operations team could watch.

## 5. How you will be assessed

- **Hidden cases.** Near the end of the build, your system runs against a private holdout of alerts served from an assessor-hosted service. The holdout uses different companies, people, and document wording, deeper ownership and payment chains, and patterns that the policies define but the development set does not exemplify. A system tuned to development wording will fail. Development scores alone are not evidence of quality.
- **Automated gates on the holdout:**
  - escalation recall of at least 0.95
  - false-alarm closure rate of at least 0.70
  - reason-code F1 of at least 0.85
  - flow-path accuracy of at least 0.90
  - beneficial-owner accuracy of at least 0.85
  - citation validity of at least 0.95
  - evidence coverage of at least 0.85

  See [docs/ASSESSMENT.md](docs/ASSESSMENT.md).
- **Presentation and Q&A,** scored on a weighted rubric that covers business and technical work (summary in docs/ASSESSMENT.md).

## 6. Deliverables, mapped to the presentation agenda

| Agenda section | What to bring |
| --- | --- |
| Client problem, business value, architecture | A value case built on the client baseline and your measured results: analyst hours saved, escalations caught, model cost per alert, and stated assumptions. An architecture diagram showing agents, contracts, the knowledge graph, tools, and guardrails. |
| Solution walkthrough and demo | A live run on an alert the assessors choose from the development set. Show the multi-hop trace, the ownership graph, one handoff that changed retrieval, the review-queue receipt, and the audit trail. Have a recorded fallback ready. |
| Evals, guardrails, monitoring, lessons learned | Your eval suite and results on development and holdout, with error analysis. Your guardrail tests, your monitoring view, and what you would change before production. |

Also submit, by the end of the build:
- The repository with exact launch commands and configuration for the service URL.
- `submissions.json` for the development set and your holdout run output.
- Your traces.
- The slide deck.

## 7. Checkpoints

| When | Checkpoint | Bring |
| --- | --- | --- |
| Day 3 | Design review (30 minutes) | Architecture, agent contracts, graph schema, eval plan |
| Day 7 | Midpoint review (30 minutes) | End-to-end run on at least 10 development alerts, first checker report, first eval results |
| Day 10 | Holdout session (90 minutes, supervised) | A build that takes the service URL as configuration and runs unattended |
| Day 11 | Dry-run presentation | Full 20-minute run-through |
