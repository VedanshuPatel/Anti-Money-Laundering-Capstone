"""Write the schema snapshot for the current contract version.

    .venv/bin/python -m tests.contract.update_snapshot

It refuses to change the snapshot of a version that already has one. A contract change needs a new
CONTRACT_VERSION, a new snapshot, a CHANGELOG line and the approvals in docs/plans/build-plan.md section 6.
"""

import sys

from aml_agent.contracts import CONTRACT_VERSION
from tests.contract._schema import SnapshotExistsError, contract_schemas, snapshot_path, write_snapshot


def main() -> int:
    path = snapshot_path(CONTRACT_VERSION)
    try:
        write_snapshot(path, CONTRACT_VERSION, contract_schemas())
    except SnapshotExistsError as exc:
        print(exc, file=sys.stderr)
        return 1
    print(f"Wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
