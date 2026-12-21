# Two limits on every run's output

Two limits hold for every alert, whatever else is decided:

1. **Every alert the system sees has one entry in `submissions.json`.** The contract says "Submit a JSON array with one object per alert", and the checker fails every check for an alert that is missing.
2. **Every escalation carries at least one reason code,** and only the contract's eight codes exist. The client wrote that "the contract expects a reason code with every escalation".

They are enforced in three places: the `Draft` model rejects an escalation with no code and a closure with one, the reviewer rejects such a draft before it is queued, and the file writer refuses to finish while an alert it has seen has no entry.

## Consequences

- The design has cases where an alert can't close and no reason code may hold, and one case the client's answer leaves with no draft (a review dated before 2025-01-01). What each of them does is not decided here. They are the open points of plan §15.8, OP-26 to OP-36 and OP-49, answered by their builders inside these two limits.
- A wrong escalation now always carries a code. The reason F1 gate allows about eight extra codes on the dev mix [Measured, plan §7.1], so that budget also limits wrong escalations.
