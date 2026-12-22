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

**Contract**

- Contract version 1.0.0 is implemented in `aml_agent.contracts`, with the five interfaces in `aml_agent.ports` (BP-01). Its JSON-schema snapshot is `tests/contract/snapshots/contracts-1.0.0.json`.
- BP-01 wrote down what `docs/contracts.md` named without fields, keeping the version at 1.0.0 because no code had implemented it: the field types (§2); the funnel's shape (OP-37); the named parts and the document and article readings (§2.1); the model-call, record, journal and trace shapes (§5); and the error bases (§6). No field the document already named was renamed. `HitComparison`'s identifier results are the field `identifiers`, and `ActivityJudgment` is `judgment` and `quote`.
- `Draft` is `alert_id` followed by `FIELDS` of `tools/evaluate.py`, in that order. The checker reads `alert_id` separately.

**Prompts**

- None yet.

**Settings and rulings**

- None yet.

**Open points answered**

- OP-47: the edition check is built in BP-06 and the policy review agent in BP-09.
- OP-37: Flow's funnel output holds raw ledger facts only. That means the credits in the lookback with their senders, the debits to three days after it, a mark on the triggering transactions, and whether the raw counts are met. The total and the outflow share come at step 5b (client, Q12). No fixture, because it is a shape.

**Other**

- `pyproject.toml` added: Python 3.12 or later, Pydantic, and pytest, mypy (strict on `src/`) and ruff as the dev group.

- The build plan and its documents are written: `docs/plans/build-plan.md`, `docs/architecture.md`, `docs/contracts.md`, `docs/adr/0001` to `0008`, `docs/test-strategy.md`, `docs/reliability-slo.md`, `docs/security-guardrails.md`, `docs/runbooks.md`, `docs/open-points.md` and `GLOSSARY.md`.
