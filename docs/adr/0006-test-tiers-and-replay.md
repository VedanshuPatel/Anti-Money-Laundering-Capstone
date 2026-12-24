# Three test tiers, with optional local replay

Tests run in three tiers. The offline tier needs no credentials and runs on every pull request using fakes and code-decided fixtures. The live tier calls the real models and runs by hand or on a schedule. The deployed tier runs the tagged container against a service URL.

Model recordings (`evals/recordings/`) are **not committed to git** and are ignored in `.gitignore`. `ReplayModelClient` remains available as an optional local cache so developers can reuse answers across local eval runs without paying twice during iteration.

| Tier | Runs | Model calls | Needs |
| --- | --- | --- | --- |
| Offline | Every pull request | Fakes in unit/contract tests; stand-ins on code-decided fixtures | Nothing secret |
| Live | By hand or on a schedule | The real platforms. Optionally cached locally in `evals/recordings/` | Cloud credentials as secrets |
| Deployed | By hand, from a tag | The real platforms, from inside the image | Cloud credentials and a service URL |

Replay sits at the `ModelClient` interface. A local recording holds the call's key, the parsed answer, the token counts and the model that answered. It holds no credentials and no request headers.

## Considered Options

- **Committed recordings replayed in pull-request CI.** Every prompt change invalidates saved keys across the repository and forces every author to re-record and commit large fixture diffs before CI turns green.
- **Hand-written fake answers for every fixture.** They drift from what the model really returns, and they can't show that a reading prompt works.
- **Real model calls in pull-request CI.** Secrets would be exposed to pull requests, runs would be slow and would sometimes fail for reasons unrelated to the change.
- **Recording HTTP traffic.** It would tie every recording to one platform's wire format. Recording at our own interface works for both platforms.

## Consequences

- Pull-request CI runs without committed recordings: it verifies unit tests, contract tests, code-decided fixtures, prompt locks, types, linting, repo checks and the container image.
- Model-backed fixtures and dev halves are validated in the live tier (`python -m evals.fixtures --record`, `python -m evals.build_half --record`), never from stale committed recordings.
- Because the replay key includes `prompt_hash`, a changed prompt automatically invalidates any local cached recording under `evals/recordings/` (`RecordingMissing` when replayed locally with `--replay`).
- `evals/recordings/` is excluded from git via `.gitignore`, from the dev-wording check and from the container.
- Cost per alert is measured in the live and deployed tiers only. Replayed calls report no cost.
- A model call's input must be identical on every run of the same case, or a local cached recording is never found. So no clock value and no run name goes into a prompt.
