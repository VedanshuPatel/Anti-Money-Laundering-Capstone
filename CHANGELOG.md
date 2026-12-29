# Changelog

One entry per release. A release is a Git tag `vMAJOR.MINOR.PATCH`, and the container image carries the same version.

Each entry records what a reader needs to tell two builds apart:

- **Contract:** the contract version (`docs/contracts.md`), and what changed in it.
- **Prompts:** each prompt whose version changed, with its old and new version.
- **Settings and rulings:** each value added or changed in `config/settings_table.toml` or `config/rulings.toml`, with its policy sentence or source.
- **Open points answered:** each `OP-nn` answered, in one line, with its fixture.
- **Other:** anything else a builder or operator needs to know.

A pull request adds its lines under "Unreleased". Tagging a release renames that heading to the version.

## Unreleased

Nothing yet.

## v0.1.1 (2026-12-29)

**Other**

- The reviewer accepts a policy threshold in a note, such as "exceeds the 10 percent threshold", when the reason it belongs to applies: 25 for `undisclosed_related_party`, 80 for `funnel_activity`, 50 for `sanctions_exposure`, and 10 and 50 for `listed_party_interest`. The numbers come from the settings table. Before this, correct notes were refused and code wrote a plainer one. The decision is not affected. The check does not test that the number is used as a threshold.
- A sentence may start with "Assume" or "Assuming" before a known name.
- Documents: the go/no-go list filled in for `v0.1.1` (`docs/go-no-go-v0.1.1.md`), a reminder in `docs/launch.md` to keep the computer awake, and test steps the team doesn't run removed from the test strategy and the go/no-go list.

## v0.1.0 (2026-12-29)

**Contract**

- Contract version 1.12.0 to 1.13.0, one optional field: `RunInfo.image_digest`, from the new setting `run.image_digest`. A run folder refuses an image other than the one that started it, when both are named. Older run folders still open. The output contract and the reason codes are untouched. The new snapshot is `tests/contract/snapshots/contracts-1.13.0.json` (BP-15).
- Contract version 1.11.0 to 1.12.0. `ArticleReading` adds the optional `offence`, one of the new `OffenceKind` values with its quote, and `covered_charges`, the charges `POL-SCREEN-2026` §7 covers, so older saved findings still load. `CaseProse` adds `assumptions`, which the writer must supply. `CaseProse` is never saved, so nothing older has to load. The output contract and the reason codes are untouched. The new snapshot is `tests/contract/snapshots/contracts-1.12.0.json`.
- Contract version 1.10.0 to 1.11.0, one optional field: `TraceEntry.sent`, the data blocks of a model call after masking. Older traces still load. The output contract is untouched. The new snapshot is `tests/contract/snapshots/contracts-1.11.0.json`.
- In contract 1.10.0, `ArticleFacts` adds optional `expected_age` and `age_match` fields. The reviewer can check a reported age against the age at publication without receiving the registry birth date.
- BP-10 adds `NarrativeSupport` and `NarrativeIssue` in contract 1.9.0. The reviewer reports the exact passage and reason for a narrative or conduct objection.
- Contract version 1.7.0 to 1.8.0: the `Journal` gains `run_state()`, with the shapes `RunState`, `AlertState` and `RecordedException`. The operations page is built from it. No other shape changed, and the output contract is untouched. The new snapshot is `tests/contract/snapshots/contracts-1.8.0.json` (BP-13).
- BP-10 adds `QuoteSupport` and `QuoteCheck` in contract 1.7.0 for the reviewer's per-citation evidence checks.
- BP-09 adds `CaseProse` in contract 1.6.0. The writer supplies prose and follow-up questions. The engine keeps control of the decision.
- BP-16 adds quoted invoice and account links, the confirming party's role and unresolved validity wording in contract 1.4.0. Older readings load with empty links and unstated fields.

- BP-16 adds optional document provenance and quoted signature, supplier letterhead, invoice amount and currency fields in contract 1.3.0. Existing readings load these as unstated.
- BP-08 extends the 1.2.0 Journal interface to save and restore screening attempts and answers within an alert (R-09) and release a reservation only on `ScreeningNotSent` (OP-48).
- BP-08 updates contract 1.1.0 to 1.2.0. Screening retains company links, per-hit decisions, article dates, flags and second-read disagreements. Identifier comparisons now cover aliases, age, city and named associates.
- Contract version 1.0.0 is implemented in `aml_agent.contracts`, with the five interfaces in `aml_agent.ports` (BP-01). Its JSON-schema snapshot is `tests/contract/snapshots/contracts-1.0.0.json`.
- BP-01 wrote down what `docs/contracts.md` named without fields, keeping the version at 1.0.0 because no code had implemented it: the field types (§2); the funnel's shape (OP-37); the named parts and the document and article readings (§2.1); the model-call, record, journal and trace shapes (§5); and the error bases (§6). No field the document already named was renamed. `HitComparison`'s identifier results are the field `identifiers`, and `ActivityJudgment` is `judgment` and `quote`.
- `Draft` is `alert_id` followed by `FIELDS` of `tools/evaluate.py`, in that order. The checker reads `alert_id` separately.

- A ledger transaction dated with a timestamp now loads as its date part (B-02). It was refused before. No field changed (BP-04).
- Contract version 1.0.0 to 1.0.1, wording only: `docs/contracts.md` §2.2 and the `FlowFindings` docstring now give both reasons `funnel` can be `None` (OP-37). No field changed, and the output contract is untouched. The new snapshot is `tests/contract/snapshots/contracts-1.0.1.json` (BP-04).
- Contract version 1.4.0 to 1.5.0, two optional fields: `FunnelSender.related` (OP-01) and `Relationships.owners_without_pct` (O-05). An owner with no usable percentage no longer makes the whole record invalid. The output contract is untouched. The new snapshot is `tests/contract/snapshots/contracts-1.5.0.json` (BP-05).
- Contract version 1.0.1 to 1.1.0: `PreflightAnswer` added, the answer to the `preflight` prompt. No other shape changed. The new snapshot is `tests/contract/snapshots/contracts-1.1.0.json` (BP-11).

**Prompts**

- `article_facts` and `article_second_read` 0.1.0 to 0.2.0 ask for the category of the alleged offence, explain each one, and list each charge the policy covers.
- `case_writer` 0.5.0 to 0.6.0 asks for up to two assumptions the conclusion depends on, in at most 50 words. `narrative_support` 0.3.0 to 0.4.0 accepts a premise worded as an assumption and the limits that code writes.
- `document_facts` 0.8.0 to 0.9.0 and `document_second_read` 0.6.0 to 0.7.0 restrict `stated_purpose` to the outgoing payment (treating supplier bank-detail change requests as `supplier_invoice` and distinguishing explicit non-invoice `other` purposes from unstated), limit `result`/`confirmed_by`/`confirmed_by_role` to `callback_record` and `supplier_letter`, and clarify multi-line `invoice_accounts` quoting. Added fixture `A-12a` for a supplier account-change payment with no invoice attached.
- `case_writer` 0.4.0 to 0.5.0 targets 150 words across the assessment, innocent explanation and next check. The note groups repeated facts and retains each dated transfer.
- `document_facts` 0.7.0 to 0.8.0 and `document_second_read` 0.5.0 to 0.6.0 require `confirmed_by` to copy the name or stated role verbatim from its quote, without adding an inferred affiliation.
- `funnel_activity` 0.2.0 to 0.3.0 clarifies that the counts cover individuals unrelated to the customer over at most ten days and compares payer type and frequency with the KYC profile.
- `case_writer` 0.3.0 to 0.4.0, `narrative_support` 0.2.0 to 0.3.0, `quote_support`, `policy_review` and `funnel_activity` 0.1.0 to 0.2.0, `document_facts` 0.6.0 to 0.7.0 and `document_second_read` 0.4.0 to 0.5.0. Each explains the placeholders that now stand for the bank's names, accounts and email addresses. Their recordings must be made again.
- BP-09 updates `case_writer` to 0.3.0. The writer and narrative reviewer receive ledger transfers as `amount_usd`. The writer uses the requested checks to keep screening and news follow-ups in scope.
- BP-09 updates `case_writer` to 0.2.0. The assessment explains which findings drive the recommendation, weighs conflicting evidence and describes how gaps limit the conclusion.
- BP-10 updates `narrative_support` to 0.2.0 to verify follow-ups against effective policy text. During repairs, the reviewer retains support only for unchanged citations in the same alert.
- BP-10 adds `narrative_support` at 0.1.0 to check the completed note and follow-ups against the writer's evidence after citation review.
- BP-07 updates `document_second_read` to 0.4.0. It reuses the extraction rules in `document_facts` 0.6.0 and adds an independent check of the evidence.
- BP-10 adds `quote_support` at 0.1.0.
- BP-09 adds `policy_review` and `case_writer` at 0.1.0.
- BP-16 updates `document_facts` to 0.6.0 and `document_second_read` to 0.3.0. Both request invoice and account links, confirmer roles, explicit grants and unresolved validity wording.

- BP-16 updates `document_facts` to 0.5.0 and `document_second_read` to 0.2.0 for the four new document fields.
- BP-08 adds `article_facts` and `article_second_read` at 0.1.0 for one article and the applicable news policy excerpt.
- Document facts: 0.3.2 to 0.4.0, aligned with the DocReading contract (BP-03).
- BP-07 adds `document_second_read` and `funnel_activity`, both at 0.1.0.
- `preflight` added at 0.1.0 (BP-11).

**Settings and rulings**

- BD-01 updated in `config/run.toml`, ADR 0002, and `docs/open-points.md`: primary is now Amazon Bedrock `global.moonshotai.kimi-k3.1` (`effort = "max"`) and fallback is Microsoft Foundry `claude-sonnet-5-6` (`effort = "medium"`).
- `config/run.toml` adds optional per-model `effort` (`low`, `medium`, `high`, `xhigh`, `max`, overridable via `AML_LLM__PRIMARY__EFFORT` / `AML_LLM__FALLBACK__EFFORT`), sets `effort = "xhigh"` on primary Foundry `claude-sonnet-5-6` while keeping Bedrock `us.openai.gpt-6.2-sol` as fallback, and records optional pricing for Bedrock `global.moonshotai.kimi-k3.1` (`4.00` in / `20.00` out per million tokens). Prompt-level `effort` overrides the model default; Kimi on Bedrock passes `additionalModelRequestFields.reasoning_effort`.
- `[prices]` added in `config/run.toml`, in US dollars per million tokens by model name. `claude-sonnet-5-6` is 2.00 in and 10.00 out, from Anthropic's price page. `us.openai.gpt-6.2-sol` is 2.20 in and 11.00 out, from a third party and not confirmed with AWS (BP-13).
- BP-09 sets `writing.routing_2025` to `use_2026_routes` (OP-25) and `writing.review_scope` to `all_in_force` (OP-45).
- BP-16 adds the `payee_authority` verdict to both alert editions. The seven authority rulings in `config/rulings.toml` link each decision to its fixture.

- BD-01: the primary platform is Microsoft Foundry with `claude-sonnet-5-6`, and the fallback is Amazon Bedrock with `us.openai.gpt-6.2-sol`. Both are set in `config/run.toml` (BP-11).
- BP-08 sets `screening.in_scope_policy` to `POL-SCREEN-2026` in `config/rulings.toml` for all in-scope reviews, including 2025 (OP-04, client Q1).
- BP-08 sets `screening.company_missing` to `discount_and_flag` with `flag = "screening_company_list_identifiers_missing"`, `blocks_closure = false` and `report_in = "narrative"` (OP-09, Q9).
- BP-08 sets `screening.person_name_agrees` to 0.90 with `flag = "screening_person_name_differs"`, `blocks_closure = false` and `report_in = "narrative"` (OP-12).
- BP-08 sets `screening.company_name_agrees` to 0.90 (OP-13), `media.age_tolerance` to zero years (OP-15) and `screening.country_normalize` to `us_state_suffix` (OP-16).
- BP-08 sets `screening.company_conflict` to `confirm_and_flag` with `flag = "screening_company_identifier_conflict"` and `report_in = "narrative"` (OP-32).
- `funnel.window_edge = "inclusive"` added in `config/rulings.toml`. Source: OP-19. BP-06 builds the loader.
- `funnel.window_edge = "inclusive"` added in `config/rulings.toml`. Source: OP-19.
- BP-07 sets `authority.ambiguous_date` to `unstated` under OP-22. Neither alert policy specifies a date order (plan §15.7).
- `config/settings_table.toml` added, with the numbers of `POL-ALERT-2025`, `POL-ALERT-2026`, `POL-SCREEN-2024` and `POL-SCREEN-2026`. Each value has its exact policy sentence beside it, and one without stops the load (BP-06).
- `config/rulings.toml`: every ruling now has `value`, `rule` and `source`. Added `funnel.lookback_days = 30` (client, Q12), `funnel.unclear_activity = "applies"` (OP-30), `round_trip.holders_2026 = "different"` (OP-10), `round_trip.final_holder_2025 = "not_counted"` (OP-11) and `sanctions.customer_is_path_entity = true` (OP-14) (BP-06).
- `config/rulings.toml`: added `funnel.related_sender` (OP-01), `funnel.unknown_sender` (OP-02), `funnel.late_kyc` (OP-62), `related.shared_owner_2025 = "direct"` (OP-07), `related.late_kyc_2025_until = 2026-04-01` (OP-08), `related.address` (OP-18) and `related.customer_owner` (OP-61) (BP-05).

**Open points answered**

- OP-63: an open accusation whose offence can't be placed under `POL-SCREEN-2026` §7 stops a closure and gives `adverse_media` as an unfinished check. Fixture: the OP-63 case in `tests/unit/policy/test_fail_safe.py`.
- OP-38: stopped alerts have their own table at the top of the operations page and are left out of its escalation and completion figures. Fixture in `tests/unit/observability/test_signals.py` (BP-13).
- OP-40: the 10-minute target is judged from `started`. The time from `first_seen` is shown with no target. Fixture in the same file (BP-13).
- OP-17: each alert has its own screening attempts, whatever another alert used for the same name. Fixture in `tests/unit/agents/test_screening_search.py` (BP-12).
- OP-41: the graph is saved with every finished step. Fixture in `tests/unit/pipeline/test_alert.py` (BP-12).
- OP-46: every run makes a fresh policy review call and never replays one. In CI, which holds no credentials, a changed verdict has no recording, so replay stops until the live tier makes a fresh call. Fixture in `tests/unit/adapters/model/test_replay.py` (BP-12).
- OP-25 uses POL-ALERT-2026 §7 for routing in both alert editions (OP-25-routing).
- OP-45 includes all effective policy families with the OP-04 screening override and excludes client answers (OP-45-dates).
- OP-04 uses the same screening and news checks for every in-scope review (P-02). Review dates before 2025-01-01 stop that alert and produce an operational exception. Alert procedure selection remains date-based.
- OP-09 allows closure if an unresolved company name match is the only concern. The narrative must explain that the list lacks both registration number and jurisdiction and ask for verification (`OP-09-missing`).
- OP-12 uses a provisional 0.90 person name threshold for sanctions and news. Keep the other identifiers and flag a list name below the threshold when birth date and nationality agree (`OP-12-near-name`).
- OP-13 uses a provisional 0.90 company name threshold for sanctions and news. OP-32 applies after a list hit meets this threshold (S-06).
- OP-15 counts only exact age on publication day (M-06).
- OP-16 treats a US nationality with and without a state as the same country (`OP-16-country`).
- OP-32 confirms a company match on the name and either registration number or jurisdiction. The narrative records any conflict with the other identifier (S-06).
- BP-16 resolves OP-05, OP-06, OP-20, OP-21, OP-23, OP-24 and OP-31. The rules cover callback validity and contact details, missing invoices, account formatting, conflicting records and unexplained payments. See `tests/unit/policy/test_payee_authority.py`.

- OP-22 leaves dates with two possible interpretations unstated. A-13 awaits independent labelling.
- OP-47: the edition check is built in BP-06 and the policy review agent in BP-09.
- OP-37: Flow's funnel output holds raw ledger facts only. That means the credits in the lookback with their senders, the debits to three days after it, a mark on the triggering transactions, and whether the raw counts are met. The total and the outflow share come at step 5b (client, Q12). No fixture, because it is a shape.
- OP-48: a screening search that could not be sent, because the connection was never made, does not count as one of the procedure's attempts. One that was sent and got no answer does. BP-08 adds the agent's fixture.
- OP-19: funnel credits whose first and last dates are ten days apart are within ten days. Fixture: the OP-19 cases in `tests/unit/agents/test_flow_funnel.py` (BP-04).
- OP-37, added to: the funnel is also absent, with the flag `funnel_ledger_unreadable`, when the customer's own ledger can't be read (BP-04).
- OP-50: a funnel sender whose account can't be read counts as a sender of its own in the raw counts. Fixture in `tests/unit/agents/test_flow_funnel.py` (BP-04).
- OP-51: when nothing readable qualifies and a ledger record can't be loaded, the path ends as `incomplete`. Fixture in `tests/unit/agents/test_flow_trace.py` (BP-04).
- OP-52 to OP-55: when a split payment is flagged, zero and negative amounts in the funnel, a loop within one holder, and which debit is traced. Fixtures in `tests/unit/agents/` (BP-04).
- OP-10: under the 2026 edition, round-tripping needs three different holders. Fixture in `tests/unit/policy/test_related_and_round_trip_rules.py` (BP-06).
- OP-11: under the 2025 edition, two other holders must stand between the customer and the end. Fixture in the same file (BP-06).
- OP-14: the customer counts as a flow-path entity for `sanctions_exposure` and `listed_party_interest`. Fixture in `tests/unit/policy/test_screening_rules.py` (BP-06).
- OP-30: when the funnel's counts and outflow hold and the KYC text is unclear, `funnel_activity` applies and the case is reported as unclear. Fixture in `tests/unit/policy/test_funnel_rule.py` (BP-06).
- OP-33: an alert whose rule is outside the edition's scope closes with a flag unless one of the edition's codes holds. Fixtures P-04 and P-05 in `tests/unit/policy/test_engine.py` (BP-06).
- OP-35: a parent or subsidiary that meets no related-party test adds no code and is flagged. Fixture in `tests/unit/policy/test_related_and_round_trip_rules.py` (BP-06).
- OP-43 and OP-44: an edition's entry names its rule set. A changed or new edition runs on reviewed numbers, marked as provisional. Fixtures in `tests/unit/policy/test_policy_config.py` and `test_editions.py` (BP-06).
- OP-56 to OP-60: a path that couldn't be fully traced, when `screening_unavailable` applies, a funnel sender of unknown type, two editions of one family in force, and an unreadable effective date. Fixtures in `tests/unit/policy/` (BP-06).
- OP-01 and OP-02: a funnel sender the registry or KYC links to the customer is not counted. One we can't place is not counted either, and is a failed check if it would decide the test. Fixtures in `tests/unit/agents/test_ownership_senders.py` and `tests/unit/policy/test_funnel_rule.py` (BP-05).
- OP-07 and OP-61: a shared owner, or a person who owns the customer, counts from 25 percent. The 2025 edition counts direct shares and the 2026 edition effective ones. Fixtures in `tests/unit/agents/test_ownership_related.py` (BP-05).
- OP-08: under the 2025 edition, a KYC profile dated after the review discloses nothing for reviews from 2026-04-01. Fixture in the same file (BP-05).
- OP-62: in the funnel test, a KYC profile dated after the review is not used, for sender links or expected activity. Fixture in `tests/unit/agents/test_ownership_senders.py` (BP-05).
- OP-18: registered addresses match when they differ only in capitals, spacing or punctuation. Fixture in `tests/unit/graph/test_registry_records.py` (BP-05).

**Other**

- The quote judge is no longer asked about a claim that says only that the source holds the quote. Code checks that, and the judge never sees the source. All such claims now read "The source contains this statement." In a live run on 2026-12-28 the judge refused two of them for `ALR-D028`, so a correct closure ended as an unfinished escalation. Every other claim is still judged (a fix to BP-10).
- BP-15 adds `docs/launch.md` and `docs/go-no-go.md`, `python -m evals.deployed_run` (the checks on a finished run) and `python -m evals.gate_report` (the gates, the errors by reason code and the value-case inputs, with no alert named). The deployed-tier workflow now makes these checks, takes over the run folder before it reads it, and passes the image digest and the 75-minute deadline.
- Pairwise surname-first person name matching (`person_names_match` in `aml_agent.agents._names`, leaving `normalize_person_name` non-destructive so comma-separated titles and company suffixes never regress) across article retry merging, article matching, Step 7 second reads, and document `confirmed_by` comparisons; `aml_agent.agents.articles.reevaluate_articles` now restores pre-resolution relevance on non-overridden articles before re-running `resolve_articles` so an invalidated withdrawal on second read cannot falsely close an alert; `aml_agent.guardrails.article_evidence.check_article` now allows lowercase hyphenated compounds (`"48-year-old"`, `"Calgary-based"`, `"Delaware-incorporated"`) while keeping numeric/code prefixes and `registration_id` strict; `aml_agent.agents.media` now matches US state qualifiers across `"Virginia"`, `"Virginia, United States"`, `"United States, Virginia"`, and `US`/`U.S.`/`USA` variants (preserving OP-16), recognizes standalone `"laundering"`, and strips leading determiners/prepositions on charge phrases; `FoundryModelClient.send` validates HTTP 200 `Message` structure/tokens/`stop_reason` and trims `Retry-After`; `aml_agent.guardrails.draft_text` accepts common question/verb starters before known entity names; `aml_agent.pipeline.masking.case_table` masks company `confirmed_by` values as `PARTY-*` with `_company_names` instead of `PERSON-*`; and `evals/fixtures/news.py` corrects the 2025 publication-date ages in `M-02`, `M-03`, and `M-09c` from 48 to 47.
- News relevance no longer depends on a list of words. A financial crime described in other words, such as laundering the proceeds of drug sales, now counts, and a charge that code has no word for is no longer dropped when another charge is withdrawn or when only the second read finds it. Added fixtures `M-09a` to `M-09c`, which need a model.
- Every case note has a line headed "Assumptions and limits" (`POL-ALERT-2026` §8). Code writes the limits and the model writes the assumptions.
- Raised the per-request model API timeout (`CALL_SECONDS`) from 120 s to 150 s across Bedrock and Foundry (`docs/reliability-slo.md` §3).
- Centralized person/entity name normalization in `aml_agent.agents._names` (stripping repeated leading person honorifics, accents, and punctuation while preserving company names) and applied it across document confirmations, article retry merging, Step 7 second reads, person article matching, and company-article associate matching; `Poller` now isolates unexpected bank/probe exceptions in `_ready()` and `_poll()` instead of stopping the entire run; and `BedrockModelClient` now handles unreadable HTTP 200 replies, malformed `ClientError` metadata, and `Retry-After` headers on 429s matching Foundry.
- Expanded `README.md` (preserving the original participant package section at the top) with setup, `aml-agent` CLI, Docker, testing, evaluation, and documentation guides, and added the interactive terminal demo CLI (`python -m evals.demo`) with offline unit tests (`tests/evals/test_demo.py`).
- `FailoverModelClient` now routes a primary `ModelRefused` to the fallback platform without counting toward the primary breaker, while keeping `ModelTruncated` and `ModelInvalidOutput` on the primary; bank `Retry-After` waits are capped at 120 seconds (`BANK_POLICY.longest_stated_wait = 120`).
- Statement coverage across `src/aml_agent/` reached 100% on the fast test suite (0 missed lines across all 117 modules), and the 30-alert synthetic policy holdout evaluation suite (`evals/policy_holdout/`) and its test suite (`tests/evals/policy_holdout/`) are now tracked in the repository.
- The trace records the masked text of every model call, noted inside `MaskingModelClient`. Trace files grow by about 60% on the fixtures.
- `trace.html` and `submissions.html` are written in the run folder with `operations.html`. Each has a list to pick the alert from. `aml-agent pages FOLDER` writes them for a run that has stopped. A failure to write them is logged and never stops the run.
- Holdout resilience: a news article with an unsupported quote is asked for once more, as documents are. An unreadable Foundry reply is retried, counts toward the breaker and moves to the fallback. A breaker keeps probing after an unexpected probe error. Screening waits 2 and then 5 seconds between tries, with the same number of attempts. No contract, prompt, setting or reason code changed (ADR 0003, `docs/reliability-slo.md` sections 3 and 4).
- Default Sonnet primary effort in `config/run.toml` is `medium` (matching Anthropic's Sonnet 5.6 baseline); `case_note.py`, `citations.py`, and `case_writer.py` use neutral supplier-payment wording when no invoice is mentioned (recorded under OP-21 in `config/rulings.toml` and `docs/open-points.md`); second-read document comparisons also normalize `confirmed_by` honorifics/punctuation/case; and Step 7 second reads now block closure only when a second read fails or changes the decision away from `close` (OP-29 refined in `docs/open-points.md`).
- Added `tqdm` to the `dev` dependency group and wired alert progress bars into `evals.build_half` and `evals.fixtures`.
- Document retries now compare raw pre-check answers on all approval-critical facts (with honorific/case-insensitive comparison for `confirmed_by`) so contradictions or unrecovered rejected boundary dates never retain `confirmed`, and only clear `unclear_validity` when every rejected boundary date is recovered. Second-read comparisons align single-invoice/single-account `invoice_accounts` with `DocReading.invoices_for()` and ignore callback/letter-only fields when both readings classify a document as `other`.
- Holdout hardening: accept alphanumeric `ENT-*` IDs in `PiiTable`, use `_is_person()` in `ownership.py` so unreadable parent companies are not treated as person owners, exclude `review_date_out_of_range` stopped alerts from `Journal.unfinished_alerts()`, remove hardcoded 2026 policy ID checks across editions/screening/notes, wire B-09 `CaseSources.queue` from `Poller.current_queue`, check the alert queue during preflight, and anchor default config paths to the repository `config/` directory.
- Removed model recording/replay caching (`ReplayModelClient`, `RecordMissing`, `--record`, `--replay`, and `evals/recordings/`), added `evals/recordings/` to `.gitignore` as a safeguard, switched live evals (`evals.fixtures --live`, `evals.build_half --live`, `evals.report --live`, `evals.quote_support --live`) to require `--live` and call real models directly with no cache, and updated ADR 0005, ADR 0006 and `docs/test-strategy.md`.
- Screening now persists candidate list hits and article matches in each alert's case graph (`CaseGraph`), saved and restored across step checkpoints.
- Model calls that hold case data no longer get the bank's known names, accounts and email addresses. The draft, the trace and the journal keep the real ones. The writer also gets a fixed list of findings. Documents are now read after Ownership instead of beside it, because it finds the names. Names that only a document mentions are still sent (`docs/security-guardrails.md` section 6.1).
- `operations.html` is written in the run folder after every alert and every 30 seconds between alerts. A failure to write it is logged and never stops the run (BP-13).
- `python -m evals.audit_match runs/<run name> --state <state file>` pairs every call the service saw with our trace, on dev and fixtures (BP-13).
- Preflight, the first health check and the breaker probes are now traced too, in `traces/none.jsonl`. `aml-agent preflight` therefore creates the run folder (BP-13).
- Each trace entry of a model call holds its cost, and each review of a draft has an entry that says who wrote the note and which checks refused it (BP-13).
- BP-10 checks each draft against saved sources and the active policy settings before posting. The writer gets up to two repairs, limited to one for role violations, then the reviewer checks a code-built note. The quote evaluation measures recall on 60 independently labelled pairs.
- BP-09 passes saved sources and review feedback through BP-12. Notes show decimal amounts and shares, name quoted policies, distinguish conflicting ages from missing information and preserve S.A.R.L. names. Documents too short to quote no longer block the draft.
- `aml-agent run` runs preflight, works the queue and finishes `submissions.json`. The same run name resumes a stopped run. A run name can hold only letters, digits, dots, dashes and underscores (BP-12).
- `aml-agent run` no longer needs `--allow-unsafe-closures`: every alert with a failed check escalates (BP-17).
- OP-39 answered: fixture U-03c has ordinary business receipts, and they are not part of the funnel's total (BP-14).
- `python -m evals.report` writes the eval report: the seven evals of `docs/test-strategy.md` section 8, each with its target and result, and a stage for each error. It runs from saved answers and is free. An eval that was not measured says so (BP-14).
- `python -m evals.fixtures --stability` asks the real models for the same alerts three times and compares the dispositions (BP-14).
- `python -m evals.fixtures` runs the whole agent on our own full alerts and scores each one with the kit's checker. 61 alerts for tracing, ownership, related parties, screening, funnels and failures of the bank service need no real model. 42 alerts on documents, news, funnels and text that gives orders need its answers once: `--record` saves them. `evals/fixtures/faults.py` breaks chosen answers with a timeout, a 500 or half an answer. Cases on hold are listed with their open point (BP-14).
- An alert that fails is tried once more from its last saved step. If it fails again it ends with a draft that code writes from the saved steps, so it has its entry. Before, it had none (OP-36, BP-17).
- That draft holds nothing a judge refused. Its citations claim only that the source holds the quote, and a refused citation is left out (OP-36, BP-17).
- `run.deadline_minutes` works. At the deadline all work stops, also a read of the queue that gets no answer, and every unfinished alert gets that draft (OP-36, BP-17).
- An alert whose queue row can't be read is now worked from its own record, also with `queue.only` (BP-17).
- A policy review that fails after its retries no longer fails the alert. The engine's decision stands and the note says so (OP-42, BP-17).
- OP-34 and OP-49 answered with no new code: neither case is expected (BP-17).
- An alert with a failed check now escalates with the code of that check, when no other reason applies. Before, the engine recommended closure, the reviewer refused it and the alert ended with no entry. The note's first line says what was not checked and that the code is not a finding. Code writes this note, so the writer is not called (BP-17).
- OP-03, OP-26, OP-27, OP-28 and OP-29 answered: the code of each failed check is in `aml_agent.policy.fail_safe`. Fixtures in `tests/unit/policy/test_fail_safe.py` and `tests/unit/pipeline/test_fail_safe_drafts.py` (BP-17).
- After a gap in the ledger or the registry, `screening_result` is `unavailable`, because a party may not have been seen (BP-17).
- `python -m evals.build_half` runs the whole agent on the dev build half and scores it with the kit's checker. It replays by default. With `--record` it asks the real model only for answers that are not saved yet (BP-12).
- `--record` asks the real model again when a call repeats in one run, and replaces the saved answer. Before, an answer the agent refused was saved and replayed for good. It also runs the preflight checks first, and starts no alert while both model platforms are down (BP-12).
- The policy review and case writer calls no longer hold the ID of a screening search. The service makes up a new ID each time, so their input changed on every run and a recording was never found (BP-12).
- `Poller` works the queue: it starts each new or unfinished alert once, runs at most `run.workers` at a time and starts none while a breaker holds the work up. With `queue.stop_when_empty` it ends after three polls with nothing to do. An alert that fails is recorded and the others go on (BP-12).
- A changed queue row is recorded with `record_exception` and not `hold_for_operator`, so an earlier reason for holding the alert is kept. An unfinished alert that changed before a restart is held with `alert_changed` and nothing is posted (BP-12).
- `Journal.seen_alerts` added. A restart still expects an entry for an alert that has left the queue (BP-12).
- `submissions.json` is rebuilt after every alert. The run is not finished while an alert it has seen has no entry (BP-12).
- `aml-agent preflight` checks the service, the policy text and both model platforms. It exits 0 when a run may start, 1 when it may not and 2 on a bad setting. One platform down, or a policy that differs from the reviewed text, is a warning (BP-12).
- `AlertPipeline` runs one alert through every step, saves each one, and starts again from the last one saved. A draft is posted once and read back. After a stop between the post and the receipt, the alert is held for the operator. Each bank request and model call has a trace entry (BP-12).
- `SqliteJournal` and `JsonlTraceSink` added in `aml_agent.adapters.store` (BP-12). The journal saves each write whole, outlives a crash, and refuses a damaged file or a second run on the same folder. The shared journal suite now also covers releasing a screening attempt and saving its result.
- The Ownership agent in `aml_agent.agents.ownership`, with registry and KYC records and effective ownership in `aml_agent.graph`. On the dev build half, read through the kit's API, beneficial owners match the labels on 28 of 28 alerts. The build-half evals now run the real Flow, Ownership and Screening agents through `HttpBankGateway`, with no stand-ins (BP-05).
- The engine lists an unreadable ownership record or a missing share as a failed check, and its flag `group_company_on_path` is now `direct_link_on_path`, since it also covers a person with a small share (BP-05).
- BP-16 checks the supplier's role, invoice and account pairing, and explicit collection authority. Unclear dates cannot qualify for the open-ended letter exception. Attached currency symbols retain invoice discrepancy flags.
- BP-08 retries connections that failed before sending, with a separate limit of three failures. Article rereads accept a shorter description of the same verified allegation.

- BP-07 adds per-document extraction, quote and account checks, independent second reads and the gated comparison with expected activity.
- `pyproject.toml` added: Python 3.12 or later, Pydantic, and pytest, mypy (strict on `src/`) and ruff as the dev group.
- In-memory fakes of the five interfaces in `aml_agent.adapters.fakes`: `FakeBankGateway`, `FakeModelClient`, `MemoryJournal`, `MemoryTraceSink` and `FakeClock`. Each passes its interface's shared suite in `tests/contract/suites/` (BP-01).
- `WorldBuilder` makes a small bank world in the kit's format for tests. The kit service loads what it builds.
- Run settings: typed models and a loader in `aml_agent.runtime.config`, and `config/run.toml`. A missing or invalid setting raises `ConfigInvalid` naming the setting, never its value, before anything runs. Environment variables `AML_<SECTION>__<KEY>` override the file. `llm.primary` and `llm.fallback` are required and have no default until BD-01 is answered.
- `aml-agent run` and `aml-agent preflight` (also `python -m aml_agent`) load the run settings and stop with exit code 2 on a bad one. `run` works the queue and writes `runs/<run name>/` (BP-12).
- The package skeleton of `docs/architecture.md` §1, with an empty package for each later ticket.
- pytest-asyncio added to the dev group, with `asyncio_mode = "auto"`.
- CI runs on every pull request with no credentials: ruff, mypy, pytest, the repo checks and the image build. `All checks` passes only when every one of them does. The build-half gate job is there and off until BP-12 (BP-02).
- `repo_checks/` holds the import rule, the dataset rule, the dev-wording check, the secret scan and the image check. Each runs with `python -m repo_checks.<name>`.
- `Dockerfile` and `.dockerignore`: the image holds `src/` and `config/` only, on Python 3.12.
- `evals/dev_split.json` splits the 52 dev alerts into a build half of 28 and a checkpoint half of 24. `listed_party_interest` and `screening_unavailable` are on one dev alert each, so they are in the build half only.
- The case graph in `aml_agent.graph`: the schema of plan §3.4, the tracing query, and snapshot and restore. NetworkX added as a dependency (BP-04).
- The Flow agent in `aml_agent.agents.flow`. It takes the numbers of the edition in force as `FlowParameters`, filled from the policy settings by `FlowParameters.of`. On the dev build half, read through the kit's API, 28 of 28 flow paths match.
- The edition check, the settings and rulings loaders and `decide` in `aml_agent.policy`. `payee_authority` has no rule until BP-16 and is reported as `rule_not_built`. `POL-SCREEN-2024` has no screening rules until OP-04 is answered in BP-08 (BP-06).
- On the dev build half, with test code standing in for Ownership and Screening, the engine's reasons match the labels on 28 of 28 alerts for the codes that need no model. That covers seven labelled reasons and no `funnel_activity`. `payee_authority` and `adverse_media` are not compared. The full gates wait for BP-12 (BP-06).
- The live and deployed tiers are workflows started by hand. BP-11 confirms the credential names.
- `aml_agent.resilience` holds the one retry layer and the circuit breaker (BP-11).
- An outage pauses a call even when it is the only one in flight: a call that has used its tries probes once, and a failed probe opens the breaker (BP-11).
- A model platform that asks for a wait of more than 20 seconds is left for the other platform at once (BP-11).
- A damaged ledger record dated outside the requested range is no longer reported (BP-11).
- A review post answered with 502 or 504 is held for the operator and never sent again (BP-11).
- `HttpBankGateway` in `aml_agent.adapters.bank.http`, built with `open_bank_gateway`. It passes the shared suite against `tools/runtime.py`. `httpx` is a new dependency.
- `FailoverModelClient` routes each call to the primary platform, then the fallback. `ReplayModelClient` records model calls and answers from the recordings, one JSON file per call. `PlatformModelClient` holds what both platform adapters share.
- `FoundryModelClient` (Claude, Anthropic SDK) and `BedrockModelClient` (any model, Converse API), built with `open_model_client`. Credentials come from `ANTHROPIC_FOUNDRY_RESOURCE`, `ANTHROPIC_FOUNDRY_API_KEY`, `AWS_REGION` and `AWS_BEARER_TOKEN_BEDROCK`, or the usual AWS variables. A prompt may set `max_tokens` and `effort` under `[parameters]`. `anthropic` and `boto3` are new dependencies.
- `tests/live/test_model_platforms.py` checks both real platforms, including that each accepts every output schema.

- The build plan and its documents are written: `docs/plans/build-plan.md`, `docs/architecture.md`, `docs/contracts.md`, `docs/adr/0001` to `0008`, `docs/test-strategy.md`, `docs/reliability-slo.md`, `docs/security-guardrails.md`, `docs/runbooks.md`, `docs/open-points.md` and `GLOSSARY.md`.
