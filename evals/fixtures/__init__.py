"""Full alerts we wrote ourselves, each with the answer the policy gives (plan section 11, docs/test-strategy.md).

    uv run python -m evals.fixtures                 run the 61 code-decided fixtures offline. It is free
    uv run python -m evals.fixtures --only S-07     run one case
    uv run python -m evals.fixtures --list          show the fixtures and what is on hold

Fixtures with documents, news or funnel activity call the real models directly with no cache:

    uv run --env-file .env python -m evals.fixtures --live --only A-01
"""
