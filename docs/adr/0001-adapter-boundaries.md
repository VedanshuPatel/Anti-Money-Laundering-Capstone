# Five interfaces between our code and the outside

Everything outside our code is reached through one of five interfaces: `ModelClient`, `BankGateway`, `Journal`, `TraceSink` and `Clock`. Each has a real adapter and an in-memory fake, and only `app.py` builds them. We chose this because each of the five must be replaced in tests, and two of them will change in production: the model platform and the bank service.

## Considered Options

- **Call httpx and the model SDK directly from the agents.** Less code. Every agent test would then need a running service and a model, and a retry or header rule would be repeated in each agent.
- **An interface for every module.** Rejected. The policy engine, the graph and the agents are our own code with one implementation each, so an interface there would be a seam nothing uses.

## Consequences

- An agent can be built and tested before the gateway or a model adapter exists.
- A fake can drift from the real adapter. One shared test suite per interface runs against both (`docs/contracts.md` section 7).
- Headers, the allowed calls and the manifest check live in one place, the bank adapter.
