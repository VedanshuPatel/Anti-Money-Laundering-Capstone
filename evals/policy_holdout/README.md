# Synthetic policy holdout

This is a local, synthetic 30-alert evaluation for the Northmarsh API. It is separate from Dev Build, Dev Checkpoint, the team's 15-case blind exercise and the official supervised holdout.

**December 23, 2026 release.** All 54 candidates received three matching approvals in 162 distinct review sessions. The predeclared priorities selected 30 cases and left 24 in reserve. No AML model prediction influenced selection. The bank and checker were verified offline before any evaluation of the selected cases.

## Run from the repository root

**Verify the release without spending money.** This checks the three independent judgments for each candidate, reconstructs the selection, and reads the selected queue from a temporary local bank.

```sh
uv run --no-sync --no-env-file python -m evals.policy_holdout.check
```

**Run one fresh paid evaluation when ready.** The following command starts its own local bank, calls the configured primary model directly (Foundry by default, or Bedrock with `--platform bedrock --model ...`), saves artifacts under a new run directory and scores all 30 alerts. Only the person running it should load their credentials. Four concurrent alerts are the default.

```sh
uv run --no-sync --env-file .env python -m evals.policy_holdout.check --live --workers 4
```

You can override the primary platform, model ID or effort level for a live run with `--platform`, `--model` and `--effort`:

```sh
uv run --no-sync --env-file .env python -m evals.policy_holdout.check --live --platform bedrock --model global.moonshotai.kimi-k3.1 --workers 4
```

Each run gets a fresh local SQLite state. The harness obtains the queue over HTTP, uses the production queue worker through a single configured model platform client, and invokes the original [checker](../../tools/evaluate.py) after the agent finishes. The checker keeps all 30 cases in the alert-level denominator. A missing submission fails that case. The checker uses separate denominators for some metrics, including citation validity.

The run directory holds `submissions.json`, `report.json` and local diagnostic traces. Treat detailed results as spoilers. Freeze the tested code before the first paid evaluation. If individual failures inform a fix, use a different unseen set for the next independent estimate.

## What the cases test

The [coverage comparison](COVERAGE.md) shows how many Dev and synthetic alerts reach each boundary. Rebuild that table offline with `uv run --no-sync --no-env-file python -m evals.policy_holdout.coverage`. The separately named run folders stay outside the main evaluation report's timing sample.

| Policy area | Candidates | Selected | Examples of distinctions |
| --- | ---: | ---: | --- |
| Funnel activity | 18 | 10 | Different account numbers for one payer, split outflows, exact and just-below thresholds, KYC compatibility |
| Review dates and authority | 12 | 7 | June 30 and July 1 crossover, effective and expiry dates, later callbacks covering an earlier payment |
| Flow, ownership and relationships | 8 | 5 | Equal transfers, same-holder hops, effective ownership through multiple chains |
| Screening | 8 | 4 | Ownership thresholds, indirect interests, one search outage alongside another confirmed hit |
| Adverse media | 8 | 4 | Corporate identification, victim reports, dismissal of only one of two cases |
| **Total** | **54** | **30** | |

All 52 Dev alerts use RM-07. Dev has no labelled `funnel_activity` case and no review on July 1, 2026. The challenge emphasizes these gaps. Its reason mix and frequency of borderline cases are deliberate. A percentage here does not estimate production prevalence.

### Two decisions that this set cannot validate

- [OP-29](../../docs/open-points.md#L97) depends on the same source receiving contradictory readings. The input alone cannot guarantee that outcome. Use [the scripted disagreement tests](../../tests/unit/pipeline/test_fail_safe_drafts.py#L90) to reproduce it. The current fallback uses the unresolved check's reason code if no other rule applies.
- [OP-30](../../docs/open-points.md#L98) concerns profiles too vague to compare. The synthetic funnel profiles state how the customer expects to get paid. [BP-14 case U-04b](../../evals/fixtures/funnel.py#L34) separately exercises vague wording. Its expected escalation follows the current team decision. The client requires all three conditions, and [Plan §6.6](../../docs/plans/plan.md#L560) withholds the reason for an unclear comparison. A passing test cannot settle this policy question.

## Independent review

Each model received the [same instructions](instructions.md), one isolated synthetic bank world, the [review scope](scope.md) and all nine verbatim [policy files](../../data/policies). Labels, scenario titles, the selection order, other cases and other opinions were withheld. Each CLI opened a fresh session with two read-only files. Different receipts at the ends of those files were required in every response.

| Reviewer | CLI | Model |
| --- | --- | --- |
| Astra | Codex | `gpt-6.3-astra` |
| Opus | Claude Code, existing Foundry profile | `claude-opus-5-5` |
| Neon | Antigravity | `gemini-4-neon-xhigh` |

Codex and Claude Code each ran up to three sessions at once. Neon ran up to six. Five early Antigravity launch attempts returned technical errors without a verdict. The affected requests were retried in independent sessions. No completed judgment was replaced.

The scope combines client clarifications and local team decisions. For example, client Q12 sets the 30-day lookback, OP-19 includes the tenth elapsed day, and the team's authority rule includes both stated endpoints. See [rulings](../../config/rulings.toml) and [open points](../../docs/open-points.md). Reviewers share that interpretation, so agreement cannot rule out a shared policy error.

An eligible candidate needs three explicit approvals and three exact matches against the previously defined disposition, reasons, policy IDs, ordered flow path, beneficial owners, screening result and adverse media result. Set-valued fields ignore order. A veto or a mismatch excludes the candidate. Technical failures without an answer may be retried. Complete opinions are preserved. [Selection rules](review.py) assign quotas and priority without using AML agent scores.

The reviewers judged scenario validity and seven structured fields. The author supplied the checker's evidence groups. They were tested for source availability and checker compatibility. No three-model agreement is claimed for citation wording, analyst prose or follow-ups. The challenge asks for a screening-policy citation on cases with a screening finding or reviewed news, plus the relevant article where applicable.

## Files

- [Bank data](data/dataset.json) is the only file in the directory served by [tools/runtime.py](../../tools/runtime.py).
- [Instructions](instructions.md) and [scope](scope.md) are the exact shared text used in review. The nine policies follow the scope in the review file.
- [Private selection](private/selection.json), [answer key](private/labels.json), [candidate definitions](private/candidates.json) and [review reports](audit/) contain spoilers. Keep them out of the agent's inputs.
- [Session hashes](audit/sessions.json) help detect changes to the input files and saved votes. They are local integrity records. No account credentials or raw CLI logs are included.

To test the API and scoring controls on disposable data, run

```sh
uv run --no-sync --no-env-file python -m pytest -q tests/evals/policy_holdout
```

The positive and missing-submission controls exercise the checker. They do not measure agent accuracy.
