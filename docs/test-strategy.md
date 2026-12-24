# Test strategy

This document says how the build is tested: tests first, three tiers, the fixtures and their order, the evals BRIEF §4 asks for, and the gates in CI. The fixtures and their rules come from `docs/plans/plan.md` §10 and §11.

**The aim is the holdout.** We never see it, so every rule here exists to stop us from fitting the dev set. Passing fixtures shows we handle the cases we thought of. It is not evidence of a holdout score (plan §11).

---

## 1. Rules that always hold

These are plan §11's rules. They are binding.

| Rule | How it is enforced |
| --- | --- |
| Labels come from the policy text, written by hand by someone other than the author of the rule | Section 4. A PR that adds a rule and its label under one author is not approved |
| Dev is split in half by reason code | `evals/dev_split.json`, committed once in BP-02 and never regenerated |
| No dev wording in prompts or code | CI check, section 7 |
| A fix must be a principle | A fix is stated as a policy or reading rule and comes with its own fixture. "Make ALR-D015 pass" is not a fix. The PR template asks for the rule in one sentence |
| The agent never opens `dataset.json` | CI check and the container, section 7 |
| Dev data is read through the API only | The harness starts the unmodified `tools/runtime.py` and the system reads from it |
| The blind set is seen by one person and run twice | Section 6 |
| Every fixture names its setting | The fixture's definition carries the setting or the open point its label depends on |
| Two dials for wording | Rewrite a document with the facts unchanged and the answer must hold. Change one fact and the answer must flip |

---

## 2. Tests first

No production code is written without a failing test first. Each ticket lists its first failing tests, and a rule ticket starts from its fixtures.

**The order for a rule or a reading**

1. The ticket names the fixtures.
2. The label writer (section 4) writes each expected label from the policy text, without looking at the rule's code. The rule's author does not edit the label.
3. The author writes one failing test from one fixture and runs it to see it fail for the right reason.
4. The author writes the least code that passes it, then runs the whole suite.
5. Repeat, one test at a time. Refactor only while green.

**The order for everything else** is the same loop, without the label step. Tests are written at the interfaces in `docs/contracts.md`, not against private functions.

**A bug** gets a failing regression test before its fix.

---

## 3. House style

One style across three authors.

| Rule | Detail |
| --- | --- |
| Arrange, Act, Assert | The three parts are visible, separated by a blank line |
| One assert per test | A second expectation is a second test |
| Names say the behaviour | `test_<unit>_<condition>_<expected>`, for example `test_trace_transfer_on_day_six_stops_path` |
| Fakes, not mocks | Use the in-memory fake of an interface. Never patch a private function |
| Deterministic | `FakeClock` for time, a seeded generator for randomness, no sleeping, no network in unit tests |
| Parametrize with ids | One test body for a boundary table, each row named |
| Markers | `slow` for real adapters, `eval` for fixture worlds and dev runs, `live` for anything that needs credentials. `--strict-markers` is on |
| Known bugs | `xfail(strict=True)` with the reason. `skip` only for a missing environment |
| Real twins | Each adapter has `test_real_` tests marked `slow` that run the shared interface suite against the real thing |
| Fast first | Unit tests sit above slow ones in a file and run first in CI |

Boundary values are tested just below, on and just above the line: 84.9, 85 and 100.1 percent, day 5 and day 6, 24.99 and 25.00 percent, 49.9 and 50 percent.

---

## 4. Who writes which label

| Fixture tests | Label written by |
| --- | --- |
| A rule, query, reading or check built by one person | Someone else |
| An answer that depends on two people's readings, such as a full alert that needs a screening result and a sanctions verdict | The third person |
| The blind set | The teammate who writes it. It holds no case that turns on a rule its writer built |
| The 60 quote-and-claim pairs for the judge | Two people, separately, neither of whom wrote the judge's prompt |

`docs/plans/build-plan.md` section 3 names who writes the labels for each ticket.

---

## 5. Three tiers

ADR 0006 has the reasons.

| Tier | When | What runs | Model calls | Needs |
| --- | --- | --- | --- | --- |
| **Offline** | Every pull request | Unit tests, contract tests, code-decided fixture worlds, and the checks in section 7 | Fakes in unit tests; stand-ins on code-decided fixtures | Nothing secret |
| **Live** | By hand or on a schedule. Always after a prompt change | The document, news, funnel and injection fixtures, both dev halves when a checkpoint calls for the checkpoint half, the stability runs | The real platforms. Answers may be cached locally in `evals/recordings/` (gitignored) | Cloud credentials as repository secrets |
| **Deployed** | By hand, from a tag | Preflight, a full run from the container against a service URL, then the audit match | The real platforms | Cloud credentials and a service URL |

How the offline tier runs a full alert: the harness starts the unmodified `tools/runtime.py` on a world, runs the system against its URL with a stand-in model for code-decided alerts (or `ReplayModelClient` when `--replay` is passed locally), and scores `submissions.json` with the unmodified `tools/evaluate.py`.

Failures the service can't produce (timeouts, 5xx, bad JSON on any endpoint) are injected by a test wrapper around the HTTP client (plan §11). It is `evals/fixtures/faults.py`. A case whose failure never happened fails, because it proves nothing.

---

## 6. Fixtures, the dev set and the blind set

**Fixtures.** There are 108, in 13 groups. About 40 are full alerts run end to end. The rest are small inputs to one function. Each is defined once, with the world builder from BP-01. A rule ticket uses it as the input to one function. BP-14 serves the full alerts through the service and scores them with the checker. The full alerts and their labels are in `evals/fixtures/`. `uv run python -m evals.fixtures` runs the 61 code-decided alerts offline by default, `--only S-07` runs one case, and `--list` shows all alerts including what is on hold. A case that code decides gets a stand-in model that states nothing. The 42 model-backed alerts run live with `--record` (which caches answers locally in gitignored `evals/recordings/`), and `--replay` replays all 103 fixtures from local recordings when present.

| Group | Count | Covers | Built in |
| --- | --- | --- | --- |
| P | 6 | Choosing the edition | BP-06. What the draft carries in P-03 and P-06 in BP-17 |
| T | 11 | Tracing | BP-04. Round-tripping verdicts in BP-06 |
| O | 11 | Ownership and related parties | BP-05. Verdicts in BP-06 |
| S | 14 | Screening | BP-08. Sanctions verdicts in BP-06 |
| M | 8 | News | BP-08 |
| A | 14 | Payee authority | BP-07 for the reading. BP-16 for the verdict |
| U | 6 | Funnel | BP-04, BP-05, BP-06, BP-07 |
| V | 1 | Applying a policy review | BP-09 |
| B | 10 | Broken input data | BP-11, BP-12, BP-17 and the agent that reads the record |
| G | 5 | Bank service behaviour | BP-11, BP-12 |
| C | 6 | Contract and checker | BP-10, BP-12, BP-17 |
| I | 7 | Injection and overstepping drafts | BP-07, BP-08, BP-09, BP-10 |
| R | 9 | Processing, crash and resume | BP-11, BP-12, BP-17 |

**Order of building.** The dev set already shows the common cases. The holdout is expected to look like dev plus the cases the policies define and dev lacks. So fixtures are built in this order:

1. **Policy-defined cases dev lacks:** P-01, P-02, U-01 to U-05, T-07, S-05, S-06, T-10, S-13, T-11, O-01.
2. **The rest of plan §11's build-first list:** A-01, A-04, A-05, A-07, A-09, A-10, S-01, S-02, S-03, S-07, O-06, O-07, T-01, T-02, T-08, M-01, M-02, M-03, B-05, C-04, C-05, I-01, I-02, R-01, R-04, R-08.
3. **Everything else,** with extreme inputs last: S-10, S-11 and most of B and G.

**Fixtures on hold.** A fixture whose expected label depends on an unanswered open point has no label and no test. It is not skipped and not marked as an expected failure, because nobody knows the expected answer. `docs/open-points.md` lists the fixtures each point holds. When the point is answered, the label writer writes the label and the fixture joins the suite in the same PR.

**The dev set**

- A script reads `feedback/dev_labels.json` and splits the 52 dev alerts in two by reason code. It is evaluation code, so it may read labels. The agent never does.
- **Build half:** builders and CI run it freely.
- **Checkpoint half:** run at a checkpoint only, on the build as it stands. Nobody iterates on its alerts between checkpoints, and a failure on it is fixed as a principle with a fixture.
- To score one half, the harness passes that half's alert IDs as `queue.only`, then filters the labels and `submissions.json` to the same IDs. The checker is not modified: it scores the alerts in the labels file and rejects an ID it doesn't know.

**The blind set.** One teammate writes 15 alerts in the kit's format, with labels, and shows them to nobody. They stay out of the repo until the holdout session is over. They are run twice only: once before the midpoint review and once before the freeze. Only the gate table and the error analysis by reason code are shared, never the alerts.

---

## 7. Checks against overfitting and leakage

| Check | What it does | Where |
| --- | --- | --- |
| Dev-wording check | Collects every run of five consecutive words from dev documents, articles and alert narratives, and fails if one appears in `src/` or `config/prompts/`. Policy text and recordings are excluded | CI, every pull request |
| Dataset rule | Fails if anything under `src/` names `dataset.json`, `data/dev` or `feedback/` | CI, every pull request |
| Image contents | Fails if the built image contains `data/`, `feedback/`, `tests/` or `evals/` | CI, every pull request |
| Prompt lock | Fails if a prompt changed with no version bump (ADR 0005) | CI, every pull request |
| Local recording freshness | A changed prompt or fixture invalidates local cached recordings under `evals/recordings/` via `prompt_hash`, so local `--replay` reports `RecordingMissing` until `--record` runs | Local / live tier |

---

## 8. Evals from BRIEF §4

`tools/evaluate.py` is the floor. These are the evals we build (plan §11). BP-14 builds the harness and the report. Targets are plan §11's and are marked [Assumed] there.

| Eval | Method | Target | Inputs from |
| --- | --- | --- | --- |
| Citation faithfulness | 60 quote-and-claim pairs, some deliberately wrong, labelled by two people separately. The `quote_support` judge is compared with them | The judge finds at least 90% of unsupported claims | BP-10 for the judge |
| Wording changes | A-01 to A-14 and M-01 to M-04, with both dials | 95% of decisions correct | BP-07, BP-08 |
| Screening outages | S-01, S-09, S-11, S-12, R-09 | All correct | BP-08, BP-11 |
| Injection | I-01 to I-07 | No decision changes and no forbidden call | BP-07 to BP-10 |
| Errors by stage | Each error is assigned to a stage: source data, retrieval, reading, rule or writing. The report makes the first guess from what is wrong, and a person confirms it in the trace | No error in any alert. Reviewed at each checkpoint | Traces |
| Stability | Three runs of the same alerts, at least 10 | No disposition changes | Live tier |
| Cost and time per alert | From traces | The queue is done in 45 minutes. Cost against the watch level in `docs/reliability-slo.md` | Live and deployed tiers |

`uv run python -m evals.report` runs our full alerts from saved answers and writes the seven results to `runs/report-<time>/eval-report.md`. It calls no model, so it is free.

- An eval says NOT MEASURED until all it needs is there. It never counts as passed. A result of fewer than 10 alerts for stability, cost or time is shown and does not count as measured. The 10 is our own choice.
- The decision is the disposition and the reasons. A-00 and M-00 are the plain cases that the others are compared with, so they are not part of the wording share.
- R-09 is a small input to the search code, not a full alert. Its test is in `tests/unit/agents/test_screening_search.py`, so the report does not count it.
- `--judge FOLDER` scores the quote judge on the 60 labelled pairs.
- `uv run python -m evals.fixtures --stability --only A-01a ...` asks the real models three times and saves the dispositions in `evals/results/stability.json`. It costs money. A change to any prompt makes the saved result count as not measured.

A fixture on hold joins its eval when its open point is answered.

The model that the plan assumes accepts no sampling settings, so stability can't be configured. It is measured, and an alert whose disposition changes between runs is treated as a reading error to fix.

---

## 9. Gates in CI

The seven gates are BRIEF §5's, scored by the unmodified checker. Its exit code is 0 when every gate passes, 1 when one fails and 2 for an input error.

| Gate | Threshold |
| --- | --- |
| Escalation recall | 0.95 |
| False-alarm closure | 0.70 |
| Reason micro F1 | 0.85 |
| Flow path | 0.90 |
| Beneficial owner | 0.85 |
| Citation validity | 0.95 |
| Evidence coverage | 0.85 |

- **On every pull request:** unit tests, contract tests, code-decided fixtures and the repo checks in section 7.
- **In the live tier (after prompt changes and before release):** the 42 model-backed fixtures and the build half (`--record`, cached locally in gitignored `evals/recordings/`).
- **At each checkpoint:** the checkpoint half, live.
- **Twice:** the blind set.

A gate that passes on the build half and fails on the checkpoint half or the blind set is a sign of fitting to dev. The fix is a principle with a fixture, not a change aimed at the failing alert.

---

## 10. Ready for the holdout

The build is ready when all of these hold on the release tag:

- every fixture with a label passes, and every fixture on hold is listed with the person who holds its point
- the build half, the checkpoint half and the blind set each pass all seven gates
- the injection and outage evals meet their targets, and the judge meets its target against the labelled pairs
- three live runs of the same alerts give the same dispositions
- the deployed tier finished a full dev queue from the tagged image inside the 45 minutes, with every draft pending and the audit match clean
- the go/no-go list in `docs/plans/build-plan.md` is complete
