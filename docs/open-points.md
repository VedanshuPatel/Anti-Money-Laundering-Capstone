# Open points

The design leaves some questions open on purpose. This register lists each one, the ticket that decides it, the tickets that also meet it, and the answer once it is given. The points come from `docs/plans/plan.md` §15.7, §15.8 and §15.9, where the full wording and the evidence for each are.

**Nothing in this document answers a point.** The "Answer" column is empty until the point is answered during the build.

---

## 1. How a point is answered

The builder of the deciding ticket answers the point when the build reaches it, not before.

1. **Read the sources.** The policy text first, then the repo (`docs/API.md`, `docs/OUTPUT_CONTRACT.md`, `tools/runtime.py`, `tools/evaluate.py`), then the client's answers (plan §15.4), then the dev labels.
2. **Write the answer as a rule,** in one or two sentences, with the policy sentence or repo fact it rests on. If nothing in the sources settles it, say so and name the basis you chose.
3. **Check the two limits** (ADR 0008). Every alert has one entry in `submissions.json`. Every escalation has at least one of the contract's eight reason codes.
4. **Give it a fixture.** Someone other than you writes the expected label from your written rule and the policy text. A fixture on hold for this point gets its label now.
5. **Record the setting.** A number from a policy sentence goes in `config/settings_table.toml` beside that sentence. Anything else goes in `config/rulings.toml` with this point's ID.
6. **Update this register** in the same PR: the answer, the basis, the fixture and the PR.
7. **Add a line to `CHANGELOG.md`.** Write an ADR only if the answer is hard to reverse, surprising and a real trade-off.
8. **Tell the team.** The PR has a section "Open points answered" and gets the review that `docs/plans/build-plan.md` section 8 names.

**Rules**

- No interim rule, default or suggested reading is written for a point before it is answered in its ticket.
- A ticket is not done while a point it decides is unanswered. If it can't be answered there, the ticket says why and where the point now sits.
- A ticket that meets a point it does not decide reports the facts in its typed findings and leaves the consequence to the deciding ticket.
- A point found during the build gets a row here before anyone acts on it. It is never decided silently in code.
- An answer can be changed later only by a PR that updates this register, the fixture and the setting together.

---

## 2. Count by ticket

`docs/plans/build-plan.md` section 3 says who has each ticket.

| Ticket | Decides |
| --- | --- |
| BP-01 | 1 |
| BP-04 | 7 |
| BP-05 | 5 |
| BP-06 | 13 |
| BP-07 | 1 |
| BP-08 | 7 |
| BP-09 | 2 |
| BP-11 | 1 |
| BP-12 | 3 |
| BP-13 | 2 |
| BP-14 | 1 |
| BP-16 | 7 |
| BP-17 | 9 |
| Answered by the ticket table | 1 |
| **Total** | **60** |

---

## 3. No rule set (plan §15.7)

| ID | Point | Decided in | Also met in | Fixture on hold | Answer |
| --- | --- | --- | --- | --- | --- |
| OP-01 | What makes a funnel sender "related" to the customer | BP-05 | BP-06, BP-07 | U-02, the related-sender label | |
| OP-02 | A funnel sender's entity record can't be read, so a person can't be told from a company | BP-05 | BP-06 | None until decided | |
| OP-03 | The funnel counts are met, but the comparison with the KYC expected activity can't be made | BP-17 | BP-06, BP-07 | None until decided | |
| OP-04 | Which screening procedure applies to reviews in 2025? | BP-08 | BP-05, BP-06 | P-02 | Apply `POL-SCREEN-2026` to every in-scope review under client Q1 (plan §15.4), including 2025. This supersedes the 2025 screening branch in plan §§5 and 6.3. Use the same parties, identifier checks, three-attempt limit and news rules throughout. The alert procedure remains date-based. Before 2025-01-01, stop that alert and log an operational exception. OP-49 covers its submission entry. See `screening.in_scope_policy` in `config/rulings.toml`. P-02 awaits independent labelling. PR branch `bp-08-screening-media`. |
| OP-05 | A callback record that states no validity period | BP-16 | BP-07 | A-03-no-validity | A callback needs a stated end date and coverage on the payment date. Under POL-ALERT-2025, a signed letter on supplier letterhead dated before payment may omit the end date. Team reading of POL-ALERT §4, plan §6.5. Fixture A-03-no-validity in `test_payee_authority.py` (BP-16, `bp-16-authority-verdicts`). |
| OP-06 | A payment made on the last day an authority record names | BP-16 | BP-07 | A-03, the last-day alert | Include both ends of the stated validity period when checking the payment date. Team reading of valid on the payment date in §4. Fixture A-03-last-day in `test_payee_authority.py` (BP-16, `bp-16-authority-verdicts`). |
| OP-07 | Under the 2025 edition, an owner who reaches 25 percent only through a holding company | BP-05 | BP-06 | None until decided | |
| OP-08 | Under the 2025 edition, a KYC profile dated after the review, for a review dated from 2026-04-01 to 2026-06-30 | BP-05 | BP-06 | O-11, the 2025-edition label | |
| OP-09 | A company hit whose list entry shows no registration number or jurisdiction we can read | BP-08 | BP-06 | OP-09-missing | When the company name agrees but the list gives neither a readable registration number nor a jurisdiction, discount the hit. This alone adds no reason code and permits closure if all other checks allow it. At the top of the narrative, identify the company, explain why the match remains unconfirmed and ask for the missing identifiers. POL-SCREEN-2026 §3 needs positive identification. BP-08 applies Q9 to companies. See `screening.company_missing` in `config/rulings.toml`. OP-09-missing awaits independent labelling. PR branch `bp-08-screening-media`. |
| OP-10 | Under the 2026 edition, a path that returns to the customer after one other holder | BP-06 | BP-04 | T-07, the customer-X-customer labels | **Rule:** no. "Three or more holders" means three different holders, so customer, X, customer is not `round_tripping`, and customer, X, Y, customer is. **Basis:** Vedanshu's decision, 2026-12-22. `POL-ALERT-2026` §5 says "three or more holders" and doesn't say whether a repeated holder counts twice. **Fixture:** `test_round_tripping_by_path_and_edition` in `tests/unit/policy/test_related_and_round_trip_rules.py`. Label to be confirmed by Jihyung. **Setting:** `round_trip.holders_2026` in `config/rulings.toml`. **PR:** BP-06 |
| OP-11 | Under the 2025 edition, a path with one holder between the customer and the end | BP-06 | BP-04 | O-09. T-07, the 2025 labels | **Rule:** no. Two or more other holders must stand between the customer and the end, and the final holder is not one of them. An undisclosed related party at the end still gets its own code. **Basis:** Vedanshu's decision, 2026-12-22. `POL-ALERT-2025` §5 says funds "pass through two or more other holders and end with the customer or a related party", which names the two separately. **Fixture:** `test_round_tripping_by_path_and_edition` in `tests/unit/policy/test_related_and_round_trip_rules.py`. Label to be confirmed by Jihyung. **Setting:** `round_trip.final_holder_2025` in `config/rulings.toml`. **PR:** BP-06 |
| OP-12 | A person hit whose name is similar but not identical | BP-08 | None | OP-12-near-name | Use a provisional minimum name similarity of 0.90 for people on the sanctions list and in news. A list hit must also meet the bank score threshold, match birth date and match nationality or an exact normalized alias (Q8). Flag a below-threshold name when birth date and nationality agree. News still needs two additional identifier categories (§7). The team will calibrate the threshold. See `screening.person_name_agrees` in `config/rulings.toml`. OP-12-near-name awaits independent labelling. PR branch `bp-08-screening-media`. |
| OP-13 | A company hit whose name is similar but not identical | BP-08 | None | S-06, the near-spelling alert | Use a provisional minimum name similarity of 0.90 for companies on the sanctions list and in news. Apply the same minimum to the bank score. Keep the legal suffix in the news comparison and require the additional identifiers under §3 or §7 as applicable. The team will calibrate the threshold. See `screening.company_name_agrees` in `config/rulings.toml`. S-06 (near spelling) awaits independent labelling. PR branch `bp-08-screening-media`. |
| OP-14 | Whether the customer counts as "a flow-path entity" for `sanctions_exposure` and `listed_party_interest` | BP-06 | BP-05, BP-08 | S-08 | **Rule:** yes. What confirmed listed persons hold of the customer counts, as it does for any other entity on the path. Nobody extra is screened because of this. **Basis:** Vedanshu's decision, 2026-12-22. `POL-SCREEN-2026` §5 says "a flow-path entity" with no exclusion, while §1 and §7 write out "other than the customer". **Fixture:** `test_confirmed_person_holding_the_customer_gives_sanctions_exposure` in `tests/unit/policy/test_screening_rules.py`. Label to be confirmed by Jihyung. **Setting:** `sanctions.customer_is_path_entity` in `config/rulings.toml`. **PR:** BP-06 |
| OP-15 | A news article that gives an age one year off | BP-08 | None | M-06 | Count age only when it equals completed years on publication day. A one-year difference contributes no identifier. POL-SCREEN-2026 §7 gives no tolerance. All four matching examples in plan §6.4 have exact ages. See `media.age_tolerance` in `config/rulings.toml`. M-06 awaits independent labelling. PR branch `bp-08-screening-media`. |
| OP-16 | A nationality written with and without a state | BP-08 | None | OP-16-country | Ignore a parenthesised state after United States for nationality comparisons. Keep the full jurisdiction for companies. POL-SCREEN-2026 §3 compares nationality. A US state qualifier leaves the country unchanged. See `screening.country_normalize` in `config/rulings.toml`. OP-16-country awaits independent labelling. PR branch `bp-08-screening-media`. |
| OP-17 | A second alert searches a name that already used its attempts | BP-12 | BP-08, BP-11 | None until decided | |
| OP-18 | A registered address written differently | BP-05 | None | O-06, the alert with the address written differently | |
| OP-19 | Funnel credits whose first and last dates are ten days apart | BP-04 | BP-06 | The three OP-19 cases in `tests/unit/agents/test_flow_funnel.py`: 9, 10 and 11 days apart. Labels to be confirmed by Jihyung | **Rule:** they count. Credits are within ten days when the last is dated at most ten days after the first, so 1 July and 11 July are and 1 July and 12 July are not. **Basis:** Vedanshu's decision, 2026-12-22. `POL-ALERT-2026` §5 says "within ten days", and the client's Q12 answer says "any ten-day span", and neither says how the edge is counted. The basis chosen is consistency with the other day limits: day 5 counts for "within 5 calendar days" (client, Q3) and day 3 counts for "within three days of the last credit" (U-03). Dev's build half has no funnel alert. **Setting:** `funnel.window_edge` in `config/rulings.toml`. The number 10 is a settings-table value (BP-06). **PR:** BP-04 |
| OP-20 | Under the 2026 edition, a callback record that doesn't say whose contact details were used | BP-16 | BP-07 | A-06, the 2026 label | Under POL-ALERT-2026, a bank callback must use details already on file. Registered numbers qualify without further provenance. The 2025 edition imposes no contact-source condition. POL-ALERT-2025 and POL-ALERT-2026 §4. Fixture A-06 in `test_payee_authority.py` (BP-16, `bp-16-authority-verdicts`). |
| OP-21 | The customer cites an invoice that is not in the file | BP-16 | BP-07 | A-12 | When the customer cites an absent invoice, require valid alternative authority for it or raise payee_authority. Explain the missing evidence and request the invoice without claiming an account mismatch. Team reading of POL-ALERT §5 and plan §6.5. Fixture A-12 in `test_payee_authority.py` (BP-16, `bp-16-authority-verdicts`). |
| OP-22 | A date that can be read two ways | BP-07 | BP-16 | A-13 | Leave both value and quote unstated when two calendar dates fit the quoted text. Keep a uniquely supported date in ISO form with its original quote. This team ruling follows §6.5's evidence requirement. Neither policy specifies a date order and dev documents use ISO dates (§15.7). Recorded in `config/rulings.toml` under `authority.ambiguous_date`. A-13 awaits an independent label. PR branch `bp-07-documents`. |
| OP-23 | An account number written with different spaces or hyphens | BP-16 | BP-07 | A-09, the "EXT 7762373" alert | Compare complete identifiers after removing only spaces and hyphens from accounts. Masked and partial accounts never qualify. Team interpretation of exact account in §4. Fixture A-09 in `test_payee_authority.py` (BP-16, `bp-16-authority-verdicts`). |
| OP-24 | One record confirms the authority and another withdraws or denies it | BP-16 | BP-07, BP-09 | A-10 | Use the latest reliable record applicable to the same invoice and account at payment. Cite both sides and withhold support if their order is unknown or tied. Team decision under the output contract conflict requirement. Fixture A-10 in `test_payee_authority.py` (BP-16, `bp-16-authority-verdicts`). |
| OP-25 | Under the 2025 edition, which reasons are "sanctions-related" for routing | BP-09 | None | None named | |

---

## 4. Escalations with no reason code (plan §15.8)

The design escalates these cases with no reason code. The second limit in ADR 0008 rules that out, so each needs an answer. No answer is given here.

| ID | Case | Decided in | Also met in | Fixture on hold | Answer |
| --- | --- | --- | --- | --- | --- |
| OP-26 | A news search fails | BP-17 | BP-08, BP-10 | C-05, the news row | |
| OP-27 | A document or the KYC profile can't be read | BP-17 | BP-05, BP-07, BP-10 | B-05. C-05, the document and KYC rows | |
| OP-28 | A party can't be identified or searched: a registry or ledger gap, a name under 3 characters, or a name the service can't compare | BP-17 | BP-04, BP-05, BP-08 | S-11, S-12. C-05, the party row | |
| OP-29 | Two reads disagree | BP-17 | BP-07, BP-08, BP-12 | A-01, the disagreement case | |
| OP-30 | The funnel counts are met but the KYC text is unclear | BP-06 | BP-07 | U-04, the unclear label | **Rule:** when the counts and the outflow hold and the KYC text is too vague to compare, `funnel_activity` applies. The verdict and the note say the comparison was unclear, and never that the activity is inconsistent. **Basis:** Vedanshu's decision, 2026-12-22. No source settles it in this direction: the client's Q12 answer says all three conditions must be met, and plan §6.6 says the code is not added. The ruling departs from both, because a missed funnel is worse than one extra review. Dev's build half has no such case. **Fixture:** the `unclear` tests in `tests/unit/policy/test_funnel_rule.py`. Label to be confirmed by Jihyung. **Setting:** `funnel.unclear_activity` in `config/rulings.toml`. **PR:** BP-06 |
| OP-31 | No invoice and no explanation for the payment | BP-16 | BP-07 | A-11, the empty-explanation alert | With neither an invoice nor a stated purpose, flag the gap for the narrative. Close if no other reason applies. Team decision based on plan §6.5, §15.8 and ADR 0008. Fixture A-11 in `test_payee_authority.py` (BP-16, `bp-16-authority-verdicts`). |
| OP-32 | A company hit whose jurisdiction agrees and whose registration number differs | BP-08 | BP-06 | S-06, the alert with a different registration number | When the list hit meets the OP-13 name threshold, confirm the hit when either registration number or jurisdiction agrees. If the other identifier differs, keep the match and state which identifier agreed and which differed in the narrative. Team ruling on N2. The specific registration number or jurisdiction test in POL-SCREEN-2026 §3 takes priority over the general instruction to discount differences. See `screening.company_conflict` in `config/rulings.toml`. S-06 (registration conflict) awaits independent labelling. PR branch `bp-08-screening-media`. |
| OP-33 | An RM-12 alert reviewed before 2026-07-01, or an unknown rule ID | BP-06 | None | P-04, P-05 | **Rule:** the edition's own codes are still tested, and any that holds is reported. If none holds, the alert closes with the flag `rule_outside_scope`. Funnel counts would go in the note only, but Flow gathers none under an edition with no funnel test (OP-37), so the note has none to show. **Basis:** Vedanshu's decision, 2026-12-22. `funnel_activity` is defined only in `POL-ALERT-2026` (client, Q12), so an earlier review can't carry it. **Fixture:** the P-04 and P-05 tests in `tests/unit/policy/test_engine.py`. Label to be confirmed by Jihyung. **Setting:** none. The rules each edition covers are in `config/settings_table.toml`. **PR:** BP-06 |
| OP-34 | Policy text changed since review, an unreviewed edition, or more than one edition in force | BP-17 | BP-06, BP-12 | P-06 | |
| OP-35 | A parent or subsidiary company of the customer on the path | BP-06 | BP-05 | None named | **Rule:** it is not a related party unless it meets one of the edition's own tests. The link is flagged as `group_company_on_path` for the note and adds no code. **Basis:** Vedanshu's decision, 2026-12-22. §3 of both alert procedures lists the tests, and being a parent or subsidiary is not among them. **Fixture:** the `group_company` tests in `tests/unit/policy/test_related_and_round_trip_rules.py`. Label to be confirmed by Jihyung. **Setting:** none. **PR:** BP-06 |
| OP-36 | The run deadline is reached, the alert record is unusable, or an alert fails twice | BP-17 | BP-10, BP-12 | C-05, the deadline and unusable-record rows. R-06 | |

---

## 5. Written in the plan but not decided (plan §15.9)

| ID | Detail or design point | Decided in | Also met in | Answer |
| --- | --- | --- | --- | --- |
| OP-37 | The fields in Flow's funnel output | BP-01 | BP-04 | **Rule:** Flow's funnel output holds raw ledger facts only. These are every credit in the lookback, with its sender (or none when the sender's account record can't be read) and whether it is one of the alert's triggering transactions. They are also every debit from the lookback to three days after it, with the same mark, and whether the raw counts are met with every sender counted. The total and the outflow share are worked out at step 5b, after Ownership has checked the senders. The funnel is absent when the alert procedure in force has no funnel test. **Basis:** the client's Q12 answer (plan §15.4): "Total: the credits from those individuals within the span", "Outflow: debits from the first of those credits to three days after the last", and "The alert's triggering transactions tell you which credits and debit raised it". Also plan §6.6's three stages, and `POL-ALERT-2026` §5 as the only edition that defines `funnel_activity`. **Recorded in:** `docs/contracts.md` §2 (`Funnel`, `FunnelCredit`, `FunnelDebit`) and §2.2. **Setting:** none, because the answer is a contract shape and the numbers 30 and 3 are settings-table values (BP-06). **Fixture:** none of its own, because a shape has no label. BP-04's U-01 test fills it. **PR:** BP-01, first PR. **Added in BP-04 (Vedanshu's decision, 2026-12-22):** the funnel is also absent when the customer's own ledger can't be read, and Flow then adds the flag `funnel_ledger_unreadable`, so the two cases can be told apart. **Fixture:** `test_funnel_ledger_unreadable_leaves_no_funnel_and_a_flag` |
| OP-38 | The operations-page row for stopped alerts | BP-13 | BP-12, BP-17 | |
| OP-39 | Ordinary business receipts added to funnel fixture U-03 | BP-14 | BP-06 | |
| OP-40 | The 10-minute latency target is measured from `first_seen`, so time waiting in the queue counts | BP-13 | BP-12 | |
| OP-41 | A graph snapshot is saved to the journal after each finished step from 3 to 7 | BP-12 | BP-04 | |
| OP-42 | The policy review call still fails after its retries, or gives a quote code can't find in the policy text after being asked once more: whether the engine's verdicts stand without the review | BP-17 | BP-09 | |
| OP-43 | A new edition: how the edition check knows the rule code covers it once a person has entered its numbers | BP-06 | None | **Rule:** each edition's entry in the settings table names the rule set that covers it (`rules`). An entry with no rule set, or one the code doesn't have, stops the load. **Basis:** Vedanshu's decision, 2026-12-22. The team doesn't expect a new policy in the holdout, so this is kept small. **Fixture:** `test_edition_may_name_another_editions_rules` and the `rules` cases in `tests/unit/policy/test_policy_config.py`. Label to be confirmed by Jihyung. **Setting:** `rules` in `config/settings_table.toml`. **PR:** BP-06 |
| OP-44 | A new or changed edition: which numbers Flow, Ownership and Screening use before the engine runs | BP-06 | BP-04, BP-05, BP-08, BP-12 | **Rule:** a changed edition runs on its own reviewed numbers, and a new one on those of the latest reviewed edition of its family. `Edition.status` marks them as provisional. What the alert then does is OP-34. **Basis:** Vedanshu's decision, 2026-12-22. The facts are still worth gathering, and no number is read from unreviewed text. **Fixture:** the `test_parameters_of_a_changed_edition` and `test_parameters_of_a_new_edition` tests in `tests/unit/policy/test_editions.py`. Label to be confirmed by Jihyung. **Setting:** none. **PR:** BP-06 |
| OP-45 | Which policies the policy review agent receives as "the policy text in force" | BP-09 | BP-03 | |
| OP-46 | How replay handles a changed setting that changes a verdict, since the saved policy review was made on the old verdict | BP-12 | BP-09, BP-11 | |
| OP-47 | Who builds the edition check and the policy review agent | Answered | | The edition check is built in BP-06 and the policy review agent in BP-09. The build has no calendar, so no day is set |

---

## 6. The last rows of plan §15.7 and §15.8

| ID | Point | What the sources say | Decided in | Also met in | Answer |
| --- | --- | --- | --- | --- | --- |
| OP-48 | A screening search that could not be sent at all, because the connection was never made: does it count as one of the procedure's attempts? | `POL-SCREEN-2026` §6: "Make at most three attempts in total for the same search." Plan §9.2 counts a dropped connection, "because the service may have counted it". Neither covers a request that never left | BP-11 | BP-08 | **Rule:** A screening search that could not be sent, because the connection was never made, does not count as one of the procedure's attempts. The next try uses the same attempt number. A search that was sent and got no answer counts. So does an attempt recorded just before a crash, because nothing shows whether it was sent (ADR 0004). The party is never called clear on an unsent search. **Basis:** `POL-SCREEN-2026` §6 limits attempts "for the same search" under the heading "Service failures". A request that never left made no search, and the service didn't fail to answer it. The service agrees: it counts a search only when it receives one (`tools/runtime.py`, `screening`). **Recorded in:** ADR 0003, `docs/reliability-slo.md` §3 and `CHANGELOG.md`. **Setting:** none, because no value can change. **Fixture:** `ScreeningNotSent` is told apart from a search with no answer in `tests/unit/adapters/bank/test_http_gateway.py`. BP-08 adds the agent's fixture, with its label written by Vedanshu from this rule. **PR:** BP-11, first PR |
| OP-49 | What the `submissions.json` entry holds for an alert whose review date is before 2025-01-01. Matters only if such a review date appears, which the team doesn't expect. Fixture P-03 is on hold | The client, on Q1: "stop the run for that alert and log it as an operational exception". `docs/OUTPUT_CONTRACT.md`: "Submit a JSON array with one object per alert. Queue the same object as the draft for that alert's review." The team's limit: every alert has one entry | BP-17 | BP-06, BP-12, BP-13 | |

---

## 6.1 Found during the build

| ID | Point | What the sources say | Decided in | Also met in | Answer |
| --- | --- | --- | --- | --- | --- |
| OP-50 | A funnel sender's account record can't be read, so its holder is unknown: how it counts in Flow's raw counts | Plan §6.6 stage 1 counts "as if every sender qualified". It doesn't cover a sender with no known holder | BP-04 | BP-05, BP-06 | **Rule:** each such account counts as one sender of its own, in the raw counts only. `sender_id` stays empty and the account is flagged. **Basis:** Vedanshu's decision, 2026-12-22. No source settles it. Missing data should not end the test before the later stages. Whether the sender counts in the verdict is not decided here. **Fixture:** `test_funnel_unreadable_sender_accounts_still_count_in_the_raw_counts`, label to be confirmed by Jihyung. **Setting:** none. **PR:** BP-04 |
| OP-51 | No readable transfer qualifies, but a record in the ledger read could not be loaded | Both alert procedures stop when "no transfer qualifies". Neither covers a record that can't be read | BP-04 | BP-17 | **Rule:** the path ends as `incomplete`, not `no_qualifying_transfer`, and the record is flagged. **Basis:** Vedanshu's decision, 2026-12-22. No source settles it. The unread record may be the next transfer, so "nothing qualifies" is not shown. What the alert then does is OP-28. **Fixture:** `test_trace_unreadable_record_and_nothing_else_qualifies_is_incomplete`, label to be confirmed by Jihyung. **Setting:** none. **PR:** BP-04 |
| OP-52 | When a split onward payment is flagged | Plan §10.2, T-06: "Path ends. Note the split". It gives no test for a split | BP-04 | None | **Rule:** flag it when nothing qualifies and two or more smaller transfers in the window add up to at least 85 percent of the amount received. The path still ends. **Basis:** Vedanshu's decision, 2026-12-22. The 85 percent is the tracing rule's own lower limit. **Fixture:** the `split` tests in `test_flow_trace.py`, label to be confirmed by Jihyung. **Setting:** none. **PR:** BP-04 |
| OP-53 | Zero or negative amounts in the funnel | Plan §10.2, B-03: "Never followed or counted. Flag". It doesn't say whether they are listed | BP-04 | BP-06 | **Rule:** they are left out of the funnel's credits and debits and flagged. **Basis:** Vedanshu's decision, 2026-12-22. A later step that adds up the lists then can't count them. **Fixture:** the `non_positive` tests in `test_flow_funnel.py`, label to be confirmed by Jihyung. **Setting:** none. **PR:** BP-04 |
| OP-54 | Money that loops between two accounts of one holder | Q4 lists a repeated holder again. Q5 lists a holder with two accounts once | BP-04 | None | **Rule:** the path stops as `loop` and is flagged, and the holder is listed once. **Basis:** Vedanshu's decision, 2026-12-22. The same holder twice in a row is listed once (plan §6.1). **Fixture:** `loop-within-one-holder` in `test_flow_trace.py`, label to be confirmed by Jihyung. **Setting:** none. **PR:** BP-04 |
| OP-55 | Which listed transaction is "the customer's debit" | `docs/API.md`: "the last one is the customer debit to trace". Plan §10.2, B-04, covers a last one that isn't | BP-04 | BP-17 | **Rule:** it must leave the account the alert names, not another account of the customer. If a listed transaction needed to pick it can't be read, the path is `incomplete` and nothing is guessed. **Basis:** Vedanshu's decision, 2026-12-22. **Fixture:** the B-04 tests in `test_flow_trace.py`, label to be confirmed by Jihyung. **Setting:** none. **PR:** BP-04 |
| OP-56 | The part of a path that could be read ends with the customer or a related party, but the path is `incomplete` | Both alert procedures' §5 need the funds to "end with" that party. Neither covers a path that couldn't be fully read | BP-06 | BP-17 | **Rule:** `round_tripping` is not added, and `flow_incomplete` is listed as a failed check. Other codes are still tested. **Basis:** Vedanshu's decision, 2026-12-22. The money may have moved on, so the end isn't shown. What the draft then does is OP-28. **Fixture:** `test_round_tripping_on_an_incomplete_path_is_not_shown`. Label to be confirmed by Jihyung. **Setting:** none. **PR:** BP-06 |
| OP-57 | Which failed searches give `screening_unavailable` | `POL-SCREEN-2026` §6 covers a service that can't return a result after the permitted attempts. It doesn't cover a search that was refused or never sent | BP-06 | BP-08, BP-17 | **Rule:** only a failure of the service, meaning no response or a 5xx error. A refused or never-sent search adds no code and is the failed check `party_not_screened`. **Basis:** Vedanshu's decision, 2026-12-22. **Fixture:** the `test_party_` tests and `test_screening_that_failed_after_its_attempts_gives_screening_unavailable` in `test_screening_rules.py`. Label to be confirmed by Jihyung. **Setting:** none. **PR:** BP-06 |
| OP-58 | How the engine treats a funnel sender whose type is unknown, until OP-02 is answered | `POL-ALERT-2026` §5 says "individuals". Plan §6.6 has no rule for a sender whose record can't be read | BP-06 | BP-05, BP-17 | **Rule:** the sender is not counted. If counting it would meet the test, `funnel_sender_unknown` is listed as a failed check. **Basis:** Vedanshu's decision, 2026-12-22. OP-02 stays open in BP-05 and may change this. **Fixture:** `test_funnel_sender_of_unknown_type_that_would_decide_it_is_a_failed_check`. Label to be confirmed by Jihyung. **Setting:** none. **PR:** BP-06 |
| OP-59 | Two editions of one family are in force: which numbers are used | Nothing. The live editions don't overlap | BP-06 | BP-12, BP-17 | **Rule:** those of the edition with the highest ID. The edition check reports both. **Basis:** Vedanshu's decision, 2026-12-22. What the alert then does stays open as OP-34. **Fixture:** `test_parameters_with_two_editions_in_force_come_from_the_highest_id`. Label to be confirmed by Jihyung. **Setting:** none. **PR:** BP-06 |
| OP-60 | A policy in one of the two families has an effective date that can't be read | Nothing. Every live policy has a readable date | BP-06 | BP-12, BP-17 | **Rule:** the edition check raises `RecordInvalid` and guesses nothing. **Basis:** Vedanshu's decision, 2026-12-22. **Fixture:** `test_check_editions_unreadable_effective_date_is_refused`. Label to be confirmed by Jihyung. **Setting:** none. **PR:** BP-06 |

---

## 7. Build decisions

These are not policy points. They are choices the team said it would make during the build.

| ID | Decision | Taken in | Recorded in | Answer |
| --- | --- | --- | --- | --- |
| BD-01 | Which platform is the primary and which the fallback, and the model each one serves | BP-11 | `config/run.toml`, ADR 0002, `CHANGELOG.md` | **Primary:** Microsoft Foundry with Claude Sonnet 5.6 (`claude-sonnet-5-6`). **Fallback:** Amazon Bedrock with GPT-6.2 Sol (`us.openai.gpt-6.2-sol`). **Basis:** Harshitha's decision, 2026-12-22. Both platforms passed `tests/live/test_model_platforms.py` on 2026-12-22 |
