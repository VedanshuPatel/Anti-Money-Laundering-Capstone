# Northmarsh AML Investigation Agent

The system investigates flagged payments for Northmarsh Bank and queues a drafted recommendation for an analyst. These are the words the team uses for it, in documents, code and reviews.

## Language

### Alerts and outcomes

**Alert**:
A flagged payment that an analyst must review.
_Avoid_: Case, ticket

**Customer**:
The alerted account's **Holder**, and the first entry on the **Flow path**.
_Avoid_: Client (the client is Northmarsh Bank), account owner

**Review date**:
The date an **Alert** is reviewed. It decides the **Edition in force**.
_Avoid_: Alert date, run date

**Disposition**:
The recommendation on an **Alert**: close or escalate.
_Avoid_: Decision, outcome, result

**Reason code**:
One of the eight codes the output contract allows for why an **Alert** escalates.
_Avoid_: Reason, flag, category

**Draft**:
The structured recommendation for one **Alert**, queued for an analyst and never final.
_Avoid_: Review, submission, report

**Receipt**:
The bank service's confirmation that a **Draft** is queued and pending.
_Avoid_: Response, acknowledgement

**Case note**:
The narrative part of a **Draft**, written for the analyst.
_Avoid_: Summary, report, explanation

**Follow-up**:
A specific question tied to one **Reason code**, for the team that handles it.
_Avoid_: Next step, action item

**Fail-safe draft**:
A valid **Draft** that escalates because something could not be checked.
_Avoid_: Error draft, fallback draft

**Code-built note**:
A **Case note** assembled from the findings without a model, used when the writer or the reviewer fails.
_Avoid_: Template note, default note

**Operational exception**:
A logged record that an **Alert** could not be investigated in the normal way, such as a **Review date** before any alert **Procedure** was in force.
_Avoid_: Error, skipped alert

### Money and parties

**Holder**:
The person or company that holds an account. The **Flow path** lists holders, not accounts.
_Avoid_: Account owner, account name

**Credited account**:
The account that received the alerted debit. Documents must support this exact account.
_Avoid_: Payee account, beneficiary account

**Flow path**:
The ordered list of **Holders** the money passed through, starting with the **Customer**.
_Avoid_: Chain, trail, route

**Hop**:
One transfer on the **Flow path**, from one account to the next.
_Avoid_: Leg, step

**Traced beneficiary**:
The last **Holder** on the **Flow path**.
_Avoid_: Payee, end recipient, ultimate beneficiary

**Effective ownership**:
A person's share of a company through every chain of owners, multiplied along each chain and added across chains.
_Avoid_: Indirect ownership, total stake

**Beneficial owner**:
A person with 25 percent or more **Effective ownership** of the **Traced beneficiary**.
_Avoid_: Owner, controller

**Related party**:
A **Holder** linked to the **Customer** by a shared director, a shared owner or a shared registered address, as the alert **Procedure** in force defines.
_Avoid_: Connected party, affiliate

**Disclosed**:
Listed in the **Customer's** KYC profile in the way the alert **Procedure** in force requires.
_Avoid_: Declared, known

**Party**:
A person or company that must be screened or searched in the news for an **Alert**.
_Avoid_: Subject, target, name

### Screening and news

**Hit**:
A candidate returned by the screening list. It is not a match until its identifiers are compared.
_Avoid_: Match, result

**Confirmed match**:
A **Hit** whose name and identifiers agree as the screening **Procedure** requires.
_Avoid_: Positive, true hit

**Discounted**:
A **Hit** or an article set aside because identifiers differ, with the difference recorded.
_Avoid_: False positive, ignored, cleared

**Clear**:
Every required search finished and no **Party** had a **Hit**.
_Avoid_: Clean, OK, passed

**Unavailable**:
A required screening could not be completed. It is never the same as **Clear**.
_Avoid_: Failed, error, no result

**Unresolved**:
A **Hit** that can be neither confirmed nor ruled out.
_Avoid_: Possible, uncertain, pending

**Unstated**:
A document doesn't say. It is not the same as false.
_Avoid_: Missing, no, unknown

### Policy

**Procedure**:
A policy that governs an **Alert**: the alert disposition procedure or the screening procedure.
_Avoid_: Rulebook, guideline

**Edition**:
One dated version of a **Procedure**, such as `POL-ALERT-2026`.
_Avoid_: Version, revision, release

**Edition in force**:
The one **Edition** of each **Procedure** that applies on the **Review date**.
_Avoid_: Current policy, latest policy

**Verdict**:
The policy engine's answer for one **Reason code**: applies or does not apply, with its inputs and evidence.
_Avoid_: Decision, result, finding

**Dispute**:
The policy review agent disagrees with a **Verdict**. The engine's answer stands.
_Avoid_: Override, correction, objection

**Gap**:
A point where the policy text doesn't settle the case, reported by the policy review agent for the **Case note**.
_Avoid_: Ambiguity, undetermined, unknown

**Settings table**:
The numbers of each **Edition**, each beside the policy sentence it came from, entered by a person.
_Avoid_: Config, parameters file, thresholds

**Ruling**:
An answer from the client or the team to a point the policy text leaves unsettled.
_Avoid_: Default, assumption, override

**Open point**:
A question the design deliberately leaves unanswered until the build reaches it.
_Avoid_: TODO, assumption, default, known issue

### Building and testing

**Fixture**:
A named test case tied to one edge case and the setting it depends on, such as `T-07`.
_Avoid_: Test case, scenario, example

**World**:
A small synthetic dataset in the kit's format that holds one or more **Fixtures**.
_Avoid_: Mock data, sample data

**Build half**:
The half of the dev **Alerts** that builders and CI may run freely.
_Avoid_: Train set, dev set

**Checkpoint half**:
The half of the dev **Alerts** that is run at checkpoints only.
_Avoid_: Test set, validation set

**Blind set**:
Fifteen **Alerts** written by one teammate and shown to nobody else, run twice only.
_Avoid_: Hidden set, secret set

**Holdout**:
The hidden **Alerts** the assessors serve, on which the **Gates** are scored.
_Avoid_: Test set, final set

**Gate**:
One of the seven automated thresholds the checker scores.
_Avoid_: Metric, check, KPI

**Run**:
One execution of the system against one bank service, with its own name and folder.
_Avoid_: Session, job, batch

**Recording**:
A saved model answer that offline tests replay.
_Avoid_: Cache, mock, cassette
