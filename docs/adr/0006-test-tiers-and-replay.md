# Three test tiers, with cache-free live model runs

Tests run in three tiers. The offline tier needs no credentials and runs on every pull request using fakes and code-decided fixtures. The live tier calls the real models directly with no replay cache and runs by hand or on a schedule. The deployed tier runs the tagged container against a service URL.

Model answers are **never cached or replayed** (`ReplayModelClient`, `--record`, `--replay`, and `evals/recordings/` have been removed). Every live run hits the real platforms fresh so model variability is observed directly rather than hidden behind saved answers.

| Tier | Runs | Model calls | Needs |
| --- | --- | --- | --- |
| Offline | Every pull request | Fakes in unit/contract tests; stand-ins on code-decided fixtures | Nothing secret |
| Live | By hand or on a schedule | The real platforms directly (`--live`, `--stability`), with no cache | Cloud credentials as secrets |
| Deployed | By hand, from a tag | The real platforms, from inside the image | Cloud credentials and a service URL |

## Considered Options

- **Committed recordings replayed in pull-request CI.** Every prompt change invalidates saved keys across the repository and forces every author to re-record and commit large fixture diffs before CI turns green.
- **Local-only recording cache.** Hides real LLM non-determinism across runs, which conflicts with evaluating model variability.
- **Hand-written fake answers for every fixture.** They drift from what the model really returns, and they can't show that a reading prompt works.
- **Real model calls in pull-request CI.** Secrets would be exposed to pull requests, runs would be slow and would sometimes fail for reasons unrelated to the change.

## Consequences

- Pull-request CI runs with no credentials and no recordings: it verifies unit tests, contract tests, code-decided fixtures, prompt locks, types, linting, repo checks and the container image.
- Model-backed fixtures and dev halves always call the real models fresh in the live tier (`python -m evals.fixtures --live`, `python -m evals.build_half --live`, `python -m evals.report --live`), surfacing real model variance on every run.
- `evals/recordings/` is never written and remains ignored in `.gitignore` as a safeguard.
- Cost and latency per alert are measured directly from live and deployed runs.
