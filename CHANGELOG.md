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

- Contract version 1.0.0 is defined in `docs/contracts.md`. No code implements it yet.

**Prompts**

- None yet.

**Settings and rulings**

- None yet.

**Open points answered**

- OP-47: the edition check is built in BP-06 and the policy review agent in BP-09.

**Other**

- The build plan and its documents are written: `docs/plans/build-plan.md`, `docs/architecture.md`, `docs/contracts.md`, `docs/adr/0001` to `0008`, `docs/test-strategy.md`, `docs/reliability-slo.md`, `docs/security-guardrails.md`, `docs/runbooks.md`, `docs/open-points.md` and `GLOSSARY.md`.
