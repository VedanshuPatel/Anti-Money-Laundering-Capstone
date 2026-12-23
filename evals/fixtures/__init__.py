"""Full alerts we wrote ourselves, each with the answer the policy gives (plan section 11, docs/test-strategy.md).

    uv run python -m evals.fixtures                 run every fixture and score it. It is free
    uv run python -m evals.fixtures --only S-07     run one case
    uv run python -m evals.fixtures --list          show the fixtures and what is on hold

Fixtures with documents or news need a real model once. This saves its answers, and costs money:

    uv run --env-file .env python -m evals.fixtures --record --only A-01
"""
