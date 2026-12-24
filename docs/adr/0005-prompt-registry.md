# Prompts are versioned files, locked by hash

Every system prompt is one TOML file in `config/prompts/`, with an ID, a version, an owner, the model parameters, the name of its output model and the text. `config/prompts/prompts.lock` records each prompt's version and hash. We chose files with a lock so that a prompt can't change without a reviewer seeing a version bump, and so that every trace entry says exactly which prompt produced an answer.

- The registry loads a prompt by ID and returns its version and hash with it.
- Every model call's trace entry records the prompt ID, version and hash.
- CI fails if a prompt's hash differs from the lock, or if its hash changed against `main` and its version did not go up.
- The replay key includes the prompt hash. A changed prompt therefore invalidates any local cached recordings under `evals/recordings/` (gitignored; ADR 0006), so a live run must re-evaluate the affected fixtures rather than reusing stale local answers.
- Each version bump gets a line in `CHANGELOG.md`.

The model ID is not in the prompt file. It is a run setting (ADR 0002).

## Considered Options

- **Prompts as strings in the code.** No version, no owner, and a change hides in an ordinary diff.
- **A prompt management service.** Nothing in the brief needs one.

## Consequences

- A prompt change costs a live run. That is intended: a prompt is the part most likely to be tuned to dev wording.
- Prompt text is checked by the dev-wording rule like code (`docs/test-strategy.md`). Examples inside a prompt are written fresh and never taken from dev.
