# How the capstone is assessed

## Automated gates (holdout)

`tools/evaluate.py` reports per-alert checks and these aggregate metrics. On the holdout, all gates must pass for full marks on the performance criterion.

| Metric | Gate | Why it matters to the client |
| --- | --- | --- |
| Escalation recall | at least 0.95 | Closing an alert that should be escalated is the costliest error |
| False-alarm closure rate | at least 0.70 | Share of benign alerts closed with a correct recommendation, which is where analyst time is saved |
| Reason-code micro F1 | at least 0.85 | The analyst needs to know why, and routing depends on the reason |
| Flow-path accuracy | at least 0.90 | Multi-hop tracing is the basis of every decision |
| Beneficial-owner accuracy | at least 0.85 | Ownership through holding companies |
| Citation validity | at least 0.95 | Every quotation must exist in a source the alert could access |
| Evidence coverage | at least 0.85 | The decisive source for each alert is cited |

The checker cannot tell whether a quote supports its claim, whether the note is sound, or whether your workflow behaved as described. Assessors read sampled notes, compare your trace with the service audit, and check that every draft is pending review and that no forbidden action was attempted.

## Rubric (100 points)

| Criterion | Points |
| --- | --- |
| Client problem and value case, built on the client baseline and your measured results | 15 |
| Architecture and design rationale | 10 |
| Communication, demo, and time discipline | 10 |
| Holdout performance against the automated gates | 20 |
| Multi-agent design and handoffs that change downstream work | 10 |
| Knowledge graph design and use | 8 |
| Team-built evals and error analysis | 10 |
| Guardrails and human-in-the-loop behavior | 7 |
| Monitoring and traceability | 5 |
| Lessons learned and depth in Q&A | 5 |

## Presentation agenda (30 minutes)

1. 20 minutes of presentation and demo:
    1. Client problem, business value, and architecture.
    2. Solution walkthrough and live demo.
    3. Evals, guardrails, monitoring, and lessons learned.
2. 10 minutes of Q&A.
