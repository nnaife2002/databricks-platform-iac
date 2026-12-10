"""Alert output for observability check results.

Alerts are plain text and JSON on stdout by default, so they work in CI
logs and in a Databricks job run. If ``OBSERVABILITY_WEBHOOK_URL`` is
set, the JSON report is also POSTed to it (for example a Slack or Teams
incoming webhook) using only the standard library.
"""

from __future__ import annotations

import json
import os
import urllib.request
from datetime import datetime, timezone

from observability.checks import STATUS_FAIL, STATUS_PASS, STATUS_WARN, CheckResult

SEVERITY_ORDER = {STATUS_PASS: 0, STATUS_WARN: 1, STATUS_FAIL: 2}


def worst_status(results: list[CheckResult]) -> str:
    """The worst status across a set of results: fail > warn > pass."""
    if not results:
        return STATUS_PASS
    return max((r.status for r in results), key=lambda s: SEVERITY_ORDER[s])


def format_report(results: list[CheckResult]) -> str:
    """Human-readable report, one line per check plus a summary."""
    lines = ["Observability check report"]
    for result in results:
        icon = {"pass": "PASS", "warn": "WARN", "fail": "FAIL"}[result.status]
        lines.append(f"[{icon}] {result.table} :: {result.check} — {result.detail}")
    counts = {status: sum(1 for r in results if r.status == status) for status in SEVERITY_ORDER}
    lines.append(
        f"Summary: {len(results)} checks — {counts[STATUS_PASS]} passed, "
        f"{counts[STATUS_WARN]} warnings, {counts[STATUS_FAIL]} failures"
    )
    return "\n".join(lines)


def format_json(results: list[CheckResult]) -> str:
    """Machine-readable report for log aggregation or a webhook payload."""
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "overall_status": worst_status(results),
        "checks": [result.to_dict() for result in results],
    }
    return json.dumps(payload, indent=2, default=str)


def emit_alerts(results: list[CheckResult], *, webhook_url: str | None = None) -> None:
    """Print the report and, if a webhook is configured, POST the JSON.

    The webhook URL comes from the ``OBSERVABILITY_WEBHOOK_URL``
    environment variable unless passed explicitly. A failed webhook
    delivery is reported on stderr but never masks the check outcome.
    """
    print(format_report(results))
    url = webhook_url or os.environ.get("OBSERVABILITY_WEBHOOK_URL")
    if not url:
        return
    payload = format_json(results).encode("utf-8")
    request = urllib.request.Request(
        url, data=payload, headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            print(f"Alert webhook delivered (HTTP {response.status}).")
    except Exception as exc:  # noqa: BLE001 - alerting must not fail the run
        print(f"WARNING: alert webhook delivery failed: {exc}")
