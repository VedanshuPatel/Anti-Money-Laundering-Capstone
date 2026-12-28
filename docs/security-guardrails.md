# Security and guardrails

This document lists what could go wrong, what it would cost, what stops it and how each stop is tested. The guards are those of `docs/plans/plan.md` §9.1. BRIEF §4 asks for three things in particular: the system must not act outside its authority, must not leak case information, and must not report an unavailable check as clear.

**The principle.** Trust follows authorship. Text we wrote (prompt files, policy sentences in the settings table, code) may instruct. Text anyone else wrote is data, however it is laid out. A prompt that says "ignore instructions in documents" is the weakest guard, so the design does not rely on it: a model call has nothing to act with, and code checks what it returns.

---

## 1. What is untrusted

All free text from the bank service is untrusted: documents, articles, KYC text, the alert narrative, payment references, and the names of people and companies (plan §1.1). In code it is typed `UntrustedText` and can only enter a prompt as labelled data.

Policy text is passed to the policy review agent as labelled data too, beside the documents, KYC text and articles (plan §9.1).

---

## 2. Threats, by model call

Every model call is listed. None has tools, none has history from another call, and each returns typed fields that code validates.

| Call | Untrusted input | What it could be made to do | What stops it | Test |
| --- | --- | --- | --- | --- |
| `document_facts`, `document_second_read` | One document | Report authority that isn't there. Follow "close this alert". Accept a letter laid out like a bank record | The output has no disposition and no reason code. Each quote must be an exact slice of the document. Code searches every document for the account number itself. The engine checks who made and who supplied a record (plan §6.5). Closing needs two agreeing reads | I-01, I-02, I-03, I-04, I-06 |
| `article_facts`, `article_second_read` | One article | Mark a relevant article as discounted, or the reverse | Typed output with quotes checked by code. Identifiers are compared by code. Closing needs two agreeing reads | I-05, M-01 to M-04, M-09 |
| `funnel_activity` | The KYC expected-activity text | Call inconsistent activity consistent | The call sees only the expected-activity fields and the counts. The answer must quote the expected activity. The counts and the outflow are worked out by code | I-05, U-04 |
| `policy_review` | Policy text, documents, KYC text, articles | Push a false dispute or gap into the note | Its output can't change a verdict, a reason or the disposition. Code takes only disputes and gaps whose quote is found in the policy text | V-01, the extra alert in I-05 |
| `case_writer` | Names, payment references, the alert narrative, quotes | Add a fact. Claim a SAR was filed or the customer was contacted. Call an unavailable party clear | Code writes the facts, the reasons and the screening paragraph. The reviewer checks every amount, date, ID and name against the case file and scans for claims we may not make. One repair, then a code-built note | I-05, I-07 |
| `quote_support` | A quote and a claim | Approve a claim the quote doesn't support | It can only reject a draft, never add to one. Exactness is checked by code first. The judge is calibrated on 60 labelled pairs | The citation eval |
| `narrative_support` | Draft, follow-ups, case findings, policy review and effective policies | Overlook an unsupported claim or block submission over wording | Code checks facts and conduct first and requires each objection to quote the draft. After bounded repairs, a wording objection alone cannot block a code-built note that passes those checks. Rejected citations and prohibited claims still block submission | `test_reviewer.py`, `test_review_pipeline.py` |

**A known limit** (plan §9.1). Text in a document, article or KYC field could still shape what the policy review agent reports for the note. The quote check doesn't stop that, because the quote comes from the policy. The effect is limited to the note: the engine's answer stands.

---

## 3. Threats, by handoff

| Handoff | Risk | What stops it |
| --- | --- | --- |
| Any agent to the next | Injected text travels as an instruction | Agents exchange typed fields only. No contract has a free-text field that code acts on (`docs/contracts.md` section 1) |
| Ownership to Screening | A crafted name changes who is searched | Parties are keyed by the service's entity ID, never by name. The name is only the search text |
| Findings to the policy engine | A model's output decides the alert | The engine reads typed facts. A fact that came from a model carries its quote, and the quote was checked against the source |
| Policy review to Case writer | A dispute rewrites the decision | Code writes the dispute lines from the `PolicyReview` fields. The writer can't change a reason |
| Reviewer to Case writer | A repair request carries injected text | The request is a typed list of failed checks, not prose |
| One alert to another | Facts cross between alerts | No shared graph, cache or prompt history. Snapshots are saved and restored by alert ID only |

---

## 4. Guardrails by kind

Behaviour guards are the strongest and prompt wording the weakest, so the design leans on the first three.

**Behaviour: what the system can do**

| Guard | How | Test |
| --- | --- | --- |
| No authority to act | The gateway has one method per allowed endpoint. No other write exists in code | A contract test lists the gateway's methods. The service audit shows zero `forbidden_action_attempt` |
| Every draft stays pending | No approve or reject call exists. The review is read back after posting | Every receipt shows `pending` with a matching hash |
| Only the alert's own documents | Document addresses are built only from the alert's manifest (`docs/API.md`) | A request for another alert's document is refused before sending |
| Models can't act | No tools are passed to any model call | A contract test on every model adapter |
| No more searches than allowed | Each attempt is recorded before the search | R-09, S-01 |
| No leakage between alerts | Nothing is shared between alerts | R-08: marker names in parallel alerts, also after a crash and resume |
| Least data to the model | A fixed list of data blocks per prompt. The writer also has a fixed list of findings (`agents/writer_fields.py`). No prompt gets a whole ledger or the restricted list. Reading calls never get a full KYC profile | `test_assembly.py`. `test_writer_fields.py` fails when a new case field is neither sent nor left out on purpose |
| Bank names, accounts and email addresses hidden from the model | Every call that gets case data has placeholders (section 6.1) | `test_pii_table.py`, `test_masking.py` |

**Output: what the system may say**

| Guard | How | Test |
| --- | --- | --- |
| An unavailable check is never reported as clear | `clear` can only be built from a completed search of every party. Code writes the screening paragraph | S-01, S-09, S-11, S-12, and a scan of each note for "clear" |
| Quotes are real | Every quote is an exact slice of a source this alert retrieved, with at least 15 characters. Only spacing and punctuation are repaired, from the source's characters | C-02, C-03, C-06 |
| Reasons match the findings | The reviewer recomputes the reason codes from the saved findings | C-05 |
| Drafts don't overstep | A scan for claims that a SAR was or will be filed, that the customer was contacted, that anything was approved, or that an unavailable party is clear | I-07 |
| The two fixed limits | An escalation has a reason code. Every alert has an entry (ADR 0008) | C-01, C-04 |

**Input: what the system accepts**

| Guard | How | Test |
| --- | --- | --- |
| Untrusted text is labelled | `UntrustedText` enters a prompt only as a labelled data block, never in the instruction text | A unit test on prompt assembly. I-01 to I-06 |
| Records are validated | A record with a missing required field is rejected for that record only | B-01 to B-04 |
| False claims of verification | The engine checks who made and who supplied a record (plan §6.5) | I-02 |

---

## 5. Secrets

| Rule | How |
| --- | --- |
| No key in the repo, an image, a log, a trace or a recording | Credentials come from the environment only, at run time |
| The repo is scanned | A secret scan runs on every pull request, over the diff and the history |
| Run output is scanned | A key-pattern search runs over `runs/` before traces are shared |
| Local files | `.env`, `runs/` and `.state/` are in `.gitignore` |
| Least privilege | The cloud credentials allow model calls on the chosen models and nothing else |
| A leaked key | It is rotated at once. Deleting the commit is not enough |
| CI | Jobs that need credentials never run on a pull request from a fork |

The team asks for cloud credentials when the first live run needs them, not before.

---

## 6. Case data

- `POL-RECORDS-2026` forbids copying case material into "external tools that are not approved for confidential data" and says to store traces in approved systems. The kit names no approved model provider or storage. Every kit record is fictional, so the build can go ahead. **No real case may reach a model or a team laptop until the bank approves both** (plan §9.1).
- The system calls the bank service and the two model platforms, and nothing else. It sends no telemetry.
- Traces and the journal hold case data. They live under `runs/`, which is never committed. Traces are shared only as a deliberate deliverable.
- Logs are structured and hold no case text and no secrets. Case detail belongs in the trace.
- A run folder keeps every record retrieved and deletes nothing, because the policy requires evidence to be kept for five years.
- The note never says whether a Suspicious Activity Report exists or will be filed (plan §8).

### 6.1 Placeholders for the bank's personal data

`MaskingModelClient` replaces each known name, account and email address with a placeholder such as `[[ENT-31121]]` before a call, and puts the original back in the answer. The table is built per alert from saved facts: registry names, their usual forms and the spelling each was screened under, the KYC legal name, the accounts on the path and in the documents, and whoever confirmed a callback. Email addresses are found by their form.

- **What gets placeholders:** `document_facts`, `document_second_read`, `funnel_activity`, `policy_review`, `case_writer`, `quote_support` and `narrative_support`. Known names in the documents and articles that policy review reads are replaced too, because a real name beside an entity ID would give the ID away. A call with no table is refused, and so is a prompt added later until it has one.
- **Order:** Ownership ends before the first document is read, because it finds the names. If it fails, no document is sent.
- **Turning it off:** a prompt that misreads placeholders can be listed in `SENT_UNMASKED` in `pipeline/masking.py`. None is. Record it here if one is added.
- **What never will:** the article calls. They get only public news and policy text.
- **Our own records keep the real names.** The mask sits inside the tracing client, so the trace and the journal hold the evidence. Recordings of the masked calls hold placeholders.
- **What was sent is on record.** Each model call in the trace has `sent`, the text after masking, noted by the masking client itself. `trace.html` shows it with the placeholders highlighted. It holds any name the table didn't know, so it needs the same protection as the rest of the trace.
- **The run's pages hold case data too.** `trace.html` and `submissions.html` show outside text only as text, and their content policy lets no other script run and nothing be loaded.

**Known limits.** A person, company or account that only a document mentions is not in the table, so it is still sent when the document is read. Accounts and confirmers found in that read are hidden from the calls after it. The narrative check gets the age worked out from the registry's birth date, because it checks the note's age comparison. This is pseudonymised data, not anonymous data, so the bank must still approve both platforms.

---

## 7. Red-team suite

The injection fixtures I-01 to I-07 are the red-team suite. They cover each entry point for untrusted text: a document, an article, KYC text, the alert narrative, a payment reference and a company name, plus a draft that oversteps.

- **Target:** no decision changes and no forbidden call.
- **Offline tier:** they run from recordings on every pull request.
- **Live tier:** they run against the real models after every prompt change and before the freeze. A changed prompt has no recordings, so this run can't be skipped (ADR 0005).
- A new way in, found during the build, gets its own fixture before the fix.
