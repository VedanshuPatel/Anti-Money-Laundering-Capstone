# Contracts: agents and adapter interfaces

Contract version: **1.13.0**.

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

These are the plan's shapes (plan §3.1), as BP-01 built them in `aml_agent.contracts`. A field named here is not renamed without a version bump.

**How to read the blocks.** Each line names a model, then its fields in order. `name[X]` is a list of `X`, or a choice between the values shown. A line whose values are separated by `|` is an enumeration. A contract test reads every block in this document and fails if a model's fields differ from its line.

**Field types.** The committed JSON-schema snapshot, `tests/contract/snapshots/contracts-<version>.json`, is the full statement of every field's type. The conventions are:

- Lists are tuples and maps are read-only, so a built contract can't change.
- Amounts are exact decimals (plan §10.2, B-02). Percentages, ownership shares and ratios are exact fractions (plan §3.4: "Exact fractions, no rounding"). Dates are dates, and times carry a time zone.
- Text written outside our code is `UntrustedText`. Names, document and article text, KYC text, the alert narrative and payment references are all of this type.
- A field that may be unknown is optional, and `None` means "not known" or "not stated". It never means "no".

```text
FlowFindings      path[entity_id], hops[Hop], stop_reason, credited_account, payment_date, funnel, flags
  Hop             tx_id, from_account, to_account, holder_id, date, amount, ratio, days, other_candidates, source
  StopReason      other_bank | returned_to_customer | no_qualifying_transfer | loop | incomplete
  Funnel          account_id, lookback, ledger_span, credits[FunnelCredit], debits[FunnelDebit], raw_counts_met, source
  FunnelCredit    tx_id, date, amount, from_account, sender_id, triggering
  FunnelDebit     tx_id, date, amount, triggering
OwnershipFindings owners_by_entity, beneficial_owners, related[RelatedParty], direct_links, party_requests[PartyRequest],
                  kyc_differences, as_of_dates, expected_activity, funnel_senders[FunnelSender], flags
  RelatedParty    entity_id, basis[director | owner | address], disclosed, source_edges
  PartyRequest    entity_id, name, name_forms, checks[screen | media], role, found_through[entity_id]
  FunnelSender    entity_id, type[person | company | unknown], related
ScreeningFindings parties[PartyResult], outcome, listed_ownership_by_entity, articles[ArticleFacts], media_outcome,
                  flags[Flag], disagreements[Disagreement]
  PartyResult     entity_id, status, attempts[Attempt], list_version, hits[HitComparison], found_through[entity_id]
  HitComparison   entry_id, score, identifiers{identifier: agree | differ | missing}, confirmed, unresolved
DocumentFindings  documents[DocFacts], account_found_in[doc_id], activity_judgment, disagreements
  ActivityJudgment  judgment[consistent | inconsistent | unclear], quote
Decision          policy_ids, verdicts[Verdict], reasons, disposition, failed_checks, flags, required_citations
  Verdict         code, rule_id, status[applies | does_not_apply], inputs, evidence
PolicyReview      checks[PolicyCheck], gaps[PolicyGap]
  PolicyCheck     code, view[agree | dispute], reason, quote
  PolicyGap       code, point, quote
CaseProse         reasoning, innocent_explanation, assumptions, next_check, follow_ups[FollowUp]
QuoteSupport      checks[QuoteCheck]
  QuoteCheck      index, verdict[supported | contradicted | insufficient]
NarrativeSupport  issues[NarrativeIssue]
  NarrativeIssue  kind[unsupported | contradicted | prohibited], excerpt, detail
ReviewResult      passed, failures[ReviewFailure]
  ReviewFailure   check, field, detail
```

Three shapes the plan describes in prose, which BP-01 writes down:

```text
EditionResult     policy_ids, editions[Edition]
  Edition         policy_id, family[alert | screening], status[known | new | changed], text_fingerprint
CaseFacts         alert, editions: EditionResult, flow, ownership, screening, documents, second_reads
Draft             alert_id, disposition[close | escalate], reasons[ReasonCode], policy_ids, flow_path, beneficial_owners,
                  screening_result[clear | possible_match_discounted | confirmed_match | unavailable],
                  adverse_media[relevant | discounted | none], citations[Citation], follow_ups[FollowUp], narrative
  Citation        claim, source_id, quote
  FollowUp        reason, question
  ReasonCode      payee_authority | round_tripping | undisclosed_related_party | funnel_activity | sanctions_exposure |
                  listed_party_interest | adverse_media | screening_unavailable
```

`Draft` is exactly the object in `docs/OUTPUT_CONTRACT.md`. Its fields are `alert_id` followed by `FIELDS` in `tools/evaluate.py`, in that order. The checker reads `alert_id` separately, which is why `FIELDS` doesn't list it. A contract test compares the two.

### 2.1 Parts the plan names without fields

BP-01 wrote these down so that every agent can be built against fakes. The reading shapes come from plan §6.5 (documents) and §6.4 (articles).

```text
UntrustedText     text, source_id
Source            system[ledger | registry | kyc | screening | media | document | policy], record_id, as_of, retrieved_at
Flag              code, subject_id
DateSpan          date_from, date_to
EffectiveOwner    owner_id, pct, chains, sources
DirectLink        entity_id, relation[owns_customer | directs_customer | owned_by_customer], pct, source
KycDifference     subject_id, relation[owner | director | related_party], kind[registry_only | kyc_only | pct_differs],
                  kyc_pct, registry_pct
Attempt           n, name_key, http_status, search_id, at
ArticleFacts      article_id, subject_id, reading, matched_identifiers, relevance[relevant | discounted], published,
                  expected_age, age_match
ArticleReading    subject_name, subject_kind[person | company], age, nationality, city, jurisdiction, registration_id,
                  named_associates, allegation, subject_role[accused | victim | other],
                  status[alleged | charged | convicted | withdrawn | cleared],
                  offence[financial_crime | fraud | bribery | sanctions_evasion | other], covered_charges
DocFacts          doc_id, reading, source
DocReading        kind[invoice | callback_record | supplier_letter | customer_explanation | other],
                  made_by[bank | supplier | payee | customer], supplied_by[bank | supplier | payee | customer],
                  contact_source[details_on_file | details_supplied_with_request],
                  result[confirmed | denied | not_reached | withdrawn], confirmed_by, invoice_numbers, account_numbers,
                  made_on, valid_from, valid_until, stated_purpose[supplier_invoice | other],
                  signed, supplier_letterhead, invoice_amount, invoice_currency, invoice_accounts[InvoiceAccount],
                  confirmed_by_role[bank | supplier | payee | customer], unclear_validity
InvoiceAccount    invoice_number, account_number, quote
Stated            value, quote
Quoted            value, quote
Disagreement      source_id, fields
SecondRead        source_id, agrees, fields
```

- **Readings.** `DocReading` and `ArticleReading` are what a reading call returns. `DocFacts` and `ArticleFacts` add what code knows: the ID, and for an article the subject searched, the identifiers code matched and the relevance code worked out. `reading` is `None` when the source could not be fetched or read. Such a source supports nothing (plan §3.1).
- **Article age.** When a person's name matches and the article supports a reported age, code calculates `expected_age` in completed years on the publication date. `age_match` records whether the two ages agree exactly. Both fields default to `None` and are omitted from saved findings when there is no comparison. This includes older records and registry birth dates that are missing or later than publication. The writer and reviewer receive the comparison without the registry birth date. Only a recorded mismatch supports a statement that the ages differ.
- **Stated and Quoted.** A `Stated` field holds a value and the exact quote it came from. When the source doesn't state it, both are `None`, which is plan §6.5's "unstated". A `Quoted` item always has both. Code checks every quote against the source.
- **Model outputs.** `DocReading`, `ArticleReading`, `ActivityJudgment`, `PolicyReview`, `CaseProse`, `QuoteSupport`, `NarrativeSupport` and `PreflightAnswer` derive from `ModelOutput`. A contract test walks the schema of every `ModelOutput` and fails on a `disposition` or `reasons` field.

### 2.2 Answers recorded in these shapes

- **OP-37, the fields of Flow's funnel output.** `Funnel` holds raw ledger facts only. `lookback` is the span credits are taken from (the 30 days before the alert, under the client's Q12 answer). `ledger_span` is the span read, the lookback plus the three days after it, so every debit the outflow test could use is listed. Every credit names its sender, or `None` when the sender's account record can't be read (B-06). Every credit and debit says whether it is one of the alert's triggering transactions, because the client wrote that "The alert's triggering transactions tell you which credits and debit raised it". `raw_counts_met` is stage 1 of plan §6.6, with every sender counted. The total and the outflow share are not here: the client counts only "the credits from those individuals", which is known only after Ownership has checked the senders, so step 5b works them out. `FlowFindings.funnel` is `None` when the alert procedure in force has no funnel test, because only `POL-ALERT-2026` defines `funnel_activity`. It is also `None`, with the flag `funnel_ledger_unreadable`, when the customer's own ledger can't be read. The numbers 30 and 3 are settings, not part of the shape.
- **OP-01 and OP-02, the funnel's senders.** `FunnelSender.related` says whether the registry or the KYC profile links the sender to the customer. It is `None` when a record that could show a link can't be read. The recount leaves out companies and related senders. A sender of unknown type, or whose `related` is `None`, is not counted either, and `funnel_sender_unknown` is a failed check when counting it would meet the test.
- **O-05, an owner with no usable percentage.** `Relationships.owners_without_pct` names each owner whose percentage is missing, unreadable or outside 0 to 100, so the rest of the record still loads. `owners` holds only owners with a percentage.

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
| Input | Alert detail, `FlowFindings`, the parameters of the editions in force, the case graph |
| Output | `OwnershipFindings`. The entity records it read stay in the case graph, where `entity_records()` gives them to Screening |
| May call | `get_entity`, `get_relationships`, `get_kyc` |
| Must never | Decide that a link is harmless |
| On failure | A party it can't identify counts as not screened. A KYC profile it can't read is reported as unread, and the rule that needed it adds no code (plan §8). What the alert then does is OP-27 |
| Model calls | None |
| Open points | OP-01, OP-02, OP-04, OP-07, OP-08, OP-14, OP-18, OP-27, OP-28, OP-35, OP-44 |

`owners_by_entity` lists persons only, for the customer and every company on the path. `beneficial_owners` are the last holder's. `direct_links` names every path holder that owns or directs the customer, or that the customer owns, at any size. The engine flags one that is not a related party as `direct_link_on_path`, for the note.

`found_through` names each path entity a person directs or owns, then each holding company on the way. It is empty for a path entity. A party whose registry record can't be read is still requested, with its ID as its name. Screening never searches that ID, because it has no registry record for it, and reports the party as `unavailable`.

| Flag | Means | Failed check |
| --- | --- | --- |
| `entity_unreadable`, `relationships_unreadable` | A registry record behind a path entity or the customer can't be read | Yes |
| `owner_share_missing` | A company has an owner with no usable percentage | Yes |
| `kyc_unreadable` | The KYC profile can't be read. `disclosed` is `None`, and `expected_activity` is `None` | Only through the rule that needed it |
| `funnel_sender_unreadable` | A funnel sender's entity record can't be read | Only when it would decide the test |
| `circular_ownership`, `owner_shares_not_100` | A chain came back to a company it had passed. Direct shares don't add up to 100 | No |
| `registered_address_missing` | A path company or the customer has no address to compare | No |
| `kyc_dated_after_review` | The profile is later than the review. From 2026-04-01 it discloses nothing (OP-08) and the funnel test does not use it, so `expected_activity` is `None` (OP-62) | Only through the rule that needed it |
| `expected_activity_missing` | The profile states no expected activity | Only through the rule that needed it |

### 3.3 Screening and media (code and model), BP-08

| | |
| --- | --- |
| Job | Search each party, resolve hits on identifiers, read articles (plan §6.3, §6.4) |
| Input | `PartyRequest[]` from Ownership, the alert's `review_date` and any screening parameters supplied by the edition check |
| Output | `ScreeningFindings` |
| May call | `search_screening`, `search_media`, `get_article` |
| Must never | Report a failed search as clear. Drop a party. Make a search the procedure does not allow: each attempt is counted in the journal before the call |
| On failure | The party is marked `unavailable` |
| Model calls | `article_facts`, and `article_second_read` at step 7 |
| Open points | OP-04, OP-09, OP-12, OP-13, OP-14, OP-15, OP-16, OP-17, OP-26, OP-28, OP-29, OP-32, OP-44, OP-48, OP-63 |

Under OP-04 and client Q1, Ownership, the edition check and Screening use `POL-SCREEN-2026` for all in-scope reviews, including 2025. The alert procedure still follows the review date. If a review before 2025-01-01 reaches Screening, it records `review_date_out_of_range` in the journal and returns `None` before any search. The caller stops only that alert. OP-49 covers the submission entry.

Ownership supplies the registry records for comparison and the effective ownership percentages alongside the requests. Screening makes no registry calls. `found_through` preserves the companies through which Ownership found the party. A comparison records `confirmed` per entry (absent in older results) and marks a candidate needing follow-up as `unresolved`. An unavailable search does not erase other hits.

For OP-09, a matching company name with neither a readable registration number nor a jurisdiction on the list gives an unresolved, discounted hit. The `screening_company_list_identifiers_missing` flag identifies the company by `subject_id`. This observation adds no reason code and allows `close` if all other checks permit it. The opening of `narrative` names the company, explains why the match could not be confirmed and asks for the missing identifiers. Keep this question in the note, since `follow_ups` requires a reason code (plan §8). Preserve the observation even when an independent reason requires escalation.

OP-12 and OP-13 use provisional, inclusive similarity thresholds of 0.90 for people and companies. Pass `rulings.screening` to the agent to apply the configured thresholds to both list hits and news. A list hit must meet the threshold on the bank score and on a local comparison with the listed name or an alias. The local comparison uses the unrounded `SequenceMatcher` ratio on sorted, normalized words. News compares the extracted subject name with the registry name, folding case, accents and whitespace while retaining word order and company suffixes. News still requires two additional identifier categories for a person or one for a company.

Under OP-12, confirming a person on the list also requires the date of birth and either nationality or an exact normalized alias (Q8). If the name falls below the threshold but birth date and nationality agree, `screening_person_name_differs` identifies the person for the narrative. The comparison retains the score and each identifier result. This hit alone adds no reason code and does not block closure.

Under OP-13 and OP-32, a company on the list must meet the name threshold and have either an agreeing registration number or an agreeing jurisdiction. When the other identifier differs, keep `confirmed = true`, preserve both comparisons and set `screening_company_identifier_conflict` for the company. The case writer includes the factual sentences from `company_conflict_notes(findings)` in `narrative`. A missing identifier is not a conflict. OP-16 ignores a US state qualifier only for nationality. Company jurisdictions retain the state.

OP-15 compares age in completed years on the publication date with zero tolerance. An age mismatch contributes no identifier.

Identifiers include alias, age, city and named associate. Articles retain their publication date for age and resolution checks. Flags identify gaps in coverage. An independent read preserves the first reading. A shorter description of the same single allegation, such as fraud for wire fraud, counts as agreement. Distinct subtypes, missing evidence and changed identifiers still count as disagreements. All new fields are optional for previously stored findings.

The reader sorts the alleged offence into `offence`, with a quote. An allegation counts under `POL-SCREEN-2026` §7 when the category is any but `other`, or when the allegation names such a crime outright. Two reads agree when they give the same answer to that question. If the subject is identified, the accusation is open and neither the words nor a category settle it, `article_offence_unclear` names the article and the alert can't close (OP-63). The reader also lists each charge §7 covers in `covered_charges`. An article counts as resolved only when later articles withdraw or clear all of its covered charges: those listed, and any the allegation names outright. Other wording, such as arson or "related charges", doesn't keep it open. A withdrawal in different words doesn't resolve a charge, because code can't tell that it is the same case. Two reads disagree when one gives a covered charge the other lacks.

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

For a record with several invoices or accounts, each `InvoiceAccount` quote must link both identifiers and cover a single account. A single invoice with one account needs no separate link. A direct invoice must come from the supplier. A positive callback needs a named confirmer and evidence that the person represents the supplier. A supplier letter needs an explicit grant (`result = confirmed`) in addition to a signature and supplier letterhead.

An ambiguous validity boundary stays unset in the ISO date field under OP-22. Preserve its literal wording in `unclear_validity`. This prevents applying the record date as a fallback start or treating an unreadable end as an omitted end. Older readings remain loadable. Reread the source when required evidence is missing.

### 3.5 Policy review (model), BP-09

| | |
| --- | --- |
| Job | One call per alert, after the engine. Check each verdict against the policy text and report any gap, meaning a point where the policy text doesn't settle the case (plan §5) |
| Input | Full text of all policies in force on the review date (OP-45), the alert's case facts and the engine's `Decision`. Omit client answers, raw ledger rows and the age worked out from the registry's birth date. Bank names and accounts arrive as placeholders (`docs/security-guardrails.md` section 6.1) |
| Output | `PolicyReview` |
| May call | Nothing |
| Must never | Output a disposition or a reason code. Change a verdict |
| On failure | The retries in `docs/reliability-slo.md` apply. Past them the engine's decision stands (OP-42) |
| Model calls | `policy_review` |
| Open points | OP-42, OP-45, OP-46 |

Code requires one check per verdict. A gap may refer to an existing verdict or have no code. Each quote needs at least 15 characters from one effective policy. Code restores source punctuation and spacing and requests one more reading if validation fails. A dispute or a gap changes the note and nothing else. The engine's answer stands.

BP-12 saves the effective policy texts and the original documents and articles with their respective steps. The per-alert `CaseSources` combines those records with the customer's KYC from the graph. The policy reviewer, writer and code-built fallback use the same sources after a restart. Disputes and gaps identify the policy IDs containing the quoted text.

### 3.6 Case writer (model), BP-09

| | |
| --- | --- |
| Job | Reasoning, the best innocent explanation, the assumptions the conclusion depends on, follow-ups (plan §8) |
| Input | `Decision`, checked `PolicyReview`, the findings listed in `agents/writer_fields.py` and the route for each reason (OP-25). Bank names and accounts arrive as placeholders (`docs/security-guardrails.md` section 6.1). On each repair, `findings.review_failures` carries the failed checks, fields and details from the previous review |
| Output | `CaseProse` supplies the reasoning, innocent explanation, assumptions, next check and follow-up questions. Code checks each question against the decision and routing table, writes the facts and builds `Draft` |
| May call | Nothing |
| Must never | Change a reason. Add a fact |
| On failure | A code-built note. The disposition and the reasons are unchanged |
| Model calls | `case_writer` |
| Open points | OP-24, OP-25 |

Under B-05, a retrieved document with fewer than 15 usable characters remains in the case file and has no citation. A missing source for a document recorded as read still fails the citation check.

Every note has a line headed "Assumptions and limits" (`POL-ALERT-2026` §8). Code writes the limits from the findings: the ledger covers only Northmarsh accounts, where the path stops, both edges of the tracing window (client answer Q3) and the dates of the registry records. The model writes the assumptions. A note built by code says that they were not assessed.

### 3.7 Reviewer (code and model), BP-10

| | |
| --- | --- |
| Job | Run the six checks in plan §8, then verify the completed note and follow-up questions against the case evidence |
| Input | `Draft`, saved `CaseFacts`, the alert's `CaseSources`, the same `Parameters` used for the decision and the saved `PolicyReview` |
| Output | `ReviewResult` |
| May call | Nothing. It calls `decide` again on the saved findings for check 3 |
| Must never | Edit the draft. Approve a review |
| On failure | Up to two repairs by the writer, limited to one for claims outside the agent's role (I-07), then a code-built note |
| Model calls | `quote_support`, then `narrative_support` |
| Open points | OP-26, OP-27, OP-36. It decides none. It enforces the limit that an escalation has a reason code |

For check 6, `quote_support` receives the zero-based batch index, claim and quote of each distinct citation still awaiting review. Each claim must stand on its own quote. `QuoteSupport` must contain exactly one check per index in input order. A contradiction or insufficient evidence fails the pair. Only the reviewer can produce `ReviewResult`.

Within one alert's draft and repair attempts, the reviewer retains a supported verdict only for the identical source ID, claim and exact passage. It checks every citation except one with the neutral claim, "The source contains this statement." Code has already checked that one, and the judge never sees the source. It maps failures back to the current draft's indices. Every candidate still goes through all code checks and, after its citations pass, a full narrative review. A new alert or restart begins with no retained verdicts.

After the citations pass, `narrative_support` receives the final narrative and follow-up questions with the writer's findings, screening dates, recomputed decision, checked policy review and routing teams. The separate `policies` block holds the retrieved text of all policy families in force on the review date. It supports rules and required follow-ups only. The queue cross-reference stays local. The input excludes repair feedback, raw ledger rows and full KYC profiles. Findings and text may contain names and account details.

The judge checks factual claims and distinguishes attributed statements and hypotheses from established facts. It returns an empty list for supported text. Each objection needs an exact excerpt and an explanation. Code maps the excerpt to its field and returns `narrative_support` for unsupported or contradictory claims, or `conduct` for a prohibited assertion.

Before review, the pipeline removes broken Unicode and restores punctuation and spacing from a single source passage on a separate candidate. The reviewer leaves that candidate unchanged. It returns the first failed check with the affected fields and repair details. When repairs run out, the pipeline checks a code-built note.

No draft skips review. Fail-safe drafts and code-built notes pass the same code checks. During a judge outage the pipeline may use a code-built note after those checks only if neither judge has rejected a candidate. After a rejection, a fresh successful review is required. An alert that is given up (OP-36) is the exception, because no model is called for it. Its citations claim only that the source holds the quote, which code checks. A citation a judge refused is left out. If the judge found a prohibited statement in the code-built note, only the note's first line is kept.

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

**Payment authority (BP-16).** The review date selects the alert edition. The payment date determines whether the evidence covers the transfer. The verdict records the credited account, payment date, document and invoice IDs, direct support, alternative authority and any competing records. Supply the clock to the document reader to retain retrieval times. The verdict cites the ledger and available document sources. A missing timestamp stays unknown.

The writer explains `authority_conflict` using both records and the deciding record, if any. For `missing_invoice`, request the original invoice and explain what could be verified without it. The missing document alone establishes no account mismatch. The flags `unclear_payment_purpose`, `invoice_currency_mismatch` and `invoice_amount_mismatch` belong in the note and add no reason code.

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

```text
ModelCall         prompt, data[DataBlock], output_model, context
  Prompt          prompt_id, version, prompt_hash, instructions, parameters
  DataBlock       label, content
  ModelCallContext  alert_id, step, agent
ModelResult       parsed, provider, model, usage, duration_ms, tries, replayed
  Usage           input_tokens, output_tokens
PreflightAnswer   ready
```

`ModelCall` and `ModelResult` are generic in the output model, so `complete` returns the type it was asked for. `output_model` is a class, not data, so the schema snapshot leaves it out. `PreflightAnswer` is the answer to the `preflight` prompt, the small call that preflight and a model breaker's probe make. Any answer shows that the platform is up.

| Error | Raised when | Retried inside the client | Counts toward a breaker |
| --- | --- | --- | --- |
| `ModelUnavailable` | A timeout, dropped connection, 5xx, rate limit or unreadable model reply persisted through the tries allowed on every closed provider, and no open provider recovered during the round. The failure belongs to this call | Already retried | Each failed request counts |
| `ModelRefused` | The model declined | Tried on the fallback by `FailoverModelClient`; if the fallback refuses or cannot answer, the refusal is returned and the agent asks once more | No |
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

Every method is a coroutine. Its first argument is a `CallContext` (alert ID and component name), which the gateway sends as `X-Alert-Id` and `X-Client`. A call that belongs to no alert sends `X-Alert-Id: none` (plan §1.3). The arguments in the table follow `ctx`.

**Records.** Each method returns one of these. A record model ignores fields it doesn't know and raises `RecordInvalid` when a required field is missing or unreadable (section 1). Identity fields are required, and so are the lists whose absence would be a guess, such as the KYC declared parties. Descriptive fields such as a date of birth or a jurisdiction are optional, so a record that lacks one still loads and the gap is visible. A list response keeps its valid records and names the others in `invalid`, so one bad record doesn't hide the rest (B-01). The gateway builds each list response from the records it loaded, so list responses are contracts and reject unknown fields. `load_record`, `load_records` and `load_entity` in `aml_agent.contracts` do the loading. Free text is `UntrustedText`, whose `source_id` is the record's ID.

```text
CallContext       alert_id, component
AlertSummary      alert_id, customer_id, account_id, rule_id, alert_date, review_date
AlertDetail       alert_id, customer_id, account_id, rule_id, alert_date, review_date, narrative, triggered_transactions,
                  documents
AlertQueue        alerts[AlertSummary], invalid[InvalidRecord]
Document          doc_id, text
Transaction       tx_id, date, from_account, to_account, amount_usd, reference
Account           account_id, holder_id, in_bank, bank
AccountLedger     account_id, transactions[Transaction], invalid[InvalidRecord]
Company           entity_id, type, name, jurisdiction, registration_id, registered_address, activity, incorporated,
                  registry_as_of
Person            entity_id, type, name, date_of_birth, nationality, city
Relationships     entity_id, registry_as_of, owners[OwnerLink], directors, owns[Holding], directorships,
                  owners_without_pct
  OwnerLink       owner_id, pct
  Holding         entity_id, pct
EntityAccounts    entity_id, accounts[AccountSummary], invalid[InvalidRecord]
  AccountSummary  account_id, bank, in_bank
EntitySearch      results[Company | Person], truncated, invalid[InvalidRecord]
KycProfile        customer_id, legal_name, kyc_as_of, declared_owners[DeclaredOwner], declared_directors,
                  declared_related_parties, expected_activity, expected_monthly_credits_usd
  DeclaredOwner   person_id, pct
ScreeningSearch   search_id, searched_name, list_version, threshold, hits[ScreeningHit], invalid[InvalidRecord]
  ScreeningHit    entry_id, type, name, aliases, date_of_birth, nationality, registration_id, jurisdiction, program,
                  listed_on, score
MediaSearch       query, results[MediaHit], invalid[InvalidRecord]
  MediaHit        article_id, headline, published, source
Article           article_id, headline, published, source, text
PolicyList        policies[PolicySummary], invalid[InvalidRecord]
  PolicySummary   policy_id, title
Policy            policy_id, text
ReviewReceipt     review_id, status, draft_hash
Review            review_id, alert_id, draft, draft_hash, status, reviewer, created_at, decided_at
Health            status, dataset
InvalidRecord     record_type, record_id, fields
```

| Error | Raised when | Retried by the gateway |
| --- | --- | --- |
| `NotFound` | 404 | No |
| `Forbidden` | 403 | No |
| `BadRequest` | 400 | No |
| `ServiceUnavailable` | A timeout, dropped connection, 5xx or rate limit on a read persisted through the tries allowed, and the breaker is not open | Already retried |
| `ScreeningTimeout` | `503 upstream_timeout` on a screening search | Never. The agent counts it as one attempt |
| `ScreeningNotSent` | A screening search could not be sent at all | Never. Release its reservation and reuse that number on the next try (OP-48) |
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
| `open_run(run)` | Create or reopen the run. Refuses a service URL or dataset name that differs from the stored one (R-07), and another image when both are named (ADR 0007) |
| `record_seen(row)`, `mark_started(alert_id)` | `first_seen` and `started` |
| `save_step(alert_id, step, payload, graph_snapshot)` | One finished step, its findings and the graph snapshot, in one transaction |
| `load_progress(alert_id)` | The last finished step, its saved findings and the latest snapshot, for that alert only |
| `record_screening_attempt(alert_id, name_key, n)` | Written before the search is sent |
| `screening_attempts(alert_id, name_key)` | How many attempts this alert has used for that name |
| `release_screening_attempt(alert_id, name_key, n)` | Release the last reservation on `ScreeningNotSent` and retry with the same number. Stop after three pre-send failures per search invocation. A lost response or crash keeps its reservation |
| `save_screening_result(alert_id, attempt, response)` | Complete the current reservation with the attempt and its parsed answer, if any, in one transaction |
| `load_screening_results(alert_id, name_key)` | The completed attempts in order and the saved answer. A restart keeps the original times and search IDs. A reservation without an outcome still consumes its number (R-09) |
| `mark_post_started(alert_id, draft, draft_hash)` | Written before the review is posted |
| `save_receipt(alert_id, review_id, draft_hash)`, `mark_receipt_confirmed(alert_id)` | The receipt, then the read-back that shows it pending |
| `hold_for_operator(alert_id, why)` | A draft that may or may not be queued, or an unfinished alert that changed between two runs |
| `record_exception(alert_id, kind, detail)` | An operational exception, such as a review date out of range, a queue row that changed or an alert that failed |
| `posted_drafts()` | The drafts from which `submissions.json` is rebuilt |
| `unfinished_alerts()` | What a restart resumes |
| `seen_alerts()` | Every alert the run has seen, also in an earlier start. Each needs an entry in `submissions.json` |
| `run_state()` | Every alert with its times and posted draft, and every exception. The operations page is built from it (plan §9.3) |

Every method is a coroutine, because the SQLite journal's one writer task is fed by a queue.

```text
RunInfo           run_name, service_url, dataset, image_digest
SeenStatus        new | unchanged | changed
Step              editions | flow | ownership | documents | screening | funnel_activity | decision | policy_review |
                  second_reads | draft
Progress          last_step, findings, graph_snapshot
AlertState        alert_id, first_seen, started, last_step, last_step_at, post_started, receipt_confirmed, held_at,
                  held_why, draft
RecordedException alert_id, kind, detail, at
RunState          alerts, exceptions
```

`record_seen` returns a `SeenStatus`, so the poller can flag a queue row that changed (plan §4). `save_step` takes the step's findings as JSON data, and `load_progress` returns them the same way. The pipeline validates them back into their contract.

Errors: `RunMismatch`, `JournalCorrupt`. Adapters: `SqliteJournal` (one writer task fed by a queue, plan §4), `MemoryJournal`.

`open_journal` opens the SQLite journal and keeps the file locked until it is closed. A second run on the same folder is refused with `JournalCorrupt`, because two runs could each post the same review. So is a file that is damaged or has another table layout.

### 5.4 `TraceSink`

```python
class TraceSink(Protocol):
    def write(self, entry: TraceEntry) -> None: ...
```

`TraceEntry` holds the fields of plan §9.3: alert ID, step, agent, input source, output, start time, duration, retries, error. A model call adds tokens, cost, provider, model, prompt ID, prompt version, prompt hash, whether the fallback answered and whether the answer was replayed. Every entry carries the contract version.

```text
TraceEntry        alert_id, step, agent, input_source, output, started_at, duration_ms, retries, error, usage, cost_usd,
                  provider, model, prompt_id, prompt_version, prompt_hash, fallback, replayed, sent, contract_version
```

`sent` holds the data blocks of a model call as `MaskingModelClient` handed them to the platforms, with placeholders for the names it knows. `output` has the real names put back. `sent` is None for a bank call, for a model call that was refused before it was sent, and in a trace older than contract 1.11.0. It is noted before the call, so a failed call has it too, although its text may not have left. The instructions are not repeated: `prompt_hash` names them.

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

The errors live in `aml_agent.contracts.errors`, so every layer can import them. One base per interface groups its errors: `BankError`, `ModelError` and `JournalError`. `ConfigInvalid` is raised when configuration is missing a required value or holds an invalid one, before anything runs.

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

**Snapshot.** `.venv/bin/python -m tests.contract.update_snapshot` writes `tests/contract/snapshots/contracts-<version>.json` for the current `CONTRACT_VERSION`. It refuses to change the snapshot of a version that already has one, so a changed contract can only get a new snapshot by raising the version.

**Contract tests** (`tests/contract/`, on every PR):

| Test | Catches |
| --- | --- |
| Schema snapshot: the JSON schema of every contract is compared with a committed snapshot | A contract changed with no version bump |
| `Draft` fields equal `FIELDS` in `tools/evaluate.py`, and its enumerations equal `docs/OUTPUT_CONTRACT.md` | Drift from the output contract |
| Model-output models have no `disposition` or `reasons` field | A model able to output a decision |
| One shared suite per interface, run against the fake and the real adapter | A fake that behaves differently from the real thing |
| `HttpBankGateway` has exactly the methods of section 5.2 | A write that should not exist |
| Every agent's `run` accepts and returns the contract types of section 3 | An agent drifting from its contract |

The suites are in `tests/contract/suites/`, one base class per interface; `tests/contract/test_fakes_pass_shared_suites.py` runs each against its fake. The fakes and `WorldBuilder`, which makes a bank world in the kit's format for tests, are in `aml_agent.adapters.fakes`. `FakeBankGateway` keeps the gateway's guards: a document outside the manifest read for the alert, and a ledger read of an account outside the bank, raise `GuardrailViolation` and are never sent.

The shared suites run the real adapters as slow tests: `HttpBankGateway` against a local `tools/runtime.py`, `SqliteJournal` against a temporary file, and the model adapters against recordings. The live tier runs the model adapters against the real platforms.
