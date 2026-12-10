"""Run the observability checks for one Delta table against its contract.

The contract YAML supplies the freshness SLA, the volume band and the
expected schema, so one command checks all three:

    python scripts/run_checks.py --table examples/sample_delta/customers \\
        --contract contracts/customers.yaml

Exit code is 0 when every check passes (warnings allowed) and 1 when
any check fails. The report is printed to stdout; set
``OBSERVABILITY_WEBHOOK_URL`` to also POST the JSON report to a webhook
(e.g. Slack or Teams).

Usage:
    python scripts/run_checks.py --table <delta-table-path> --contract <contract.yaml>
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml

# Allow running from the repository root without installing the package.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from observability.alerts import emit_alerts, worst_status  # noqa: E402
from observability.checks import STATUS_FAIL, run_checks  # noqa: E402


def load_contract(path: Path) -> dict:
    with path.open() as fh:
        contract = yaml.safe_load(fh)
    if not isinstance(contract, dict) or "table" not in contract:
        raise ValueError(f"{path} is not a valid data contract (missing 'table')")
    return contract


def main() -> int:
    parser = argparse.ArgumentParser(description="Run observability checks for a Delta table.")
    parser.add_argument("--table", required=True, help="Path to the Delta table directory.")
    parser.add_argument("--contract", required=True, help="Path to the data-contract YAML file.")
    args = parser.parse_args()

    contract = load_contract(Path(args.contract))
    results = run_checks(args.table, contract)
    emit_alerts(results)
    return 1 if worst_status(results) == STATUS_FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
