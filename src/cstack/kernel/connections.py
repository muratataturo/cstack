"""Environment variable diagnostics that report names/state only, never secret values."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Mapping, Sequence


@dataclass(frozen=True)
class ConnectionSpec:
    name: str
    env_var: str
    required: bool = False
    min_length: int = 1
    role: str = "system"
    description: str = ""


DEFAULT_CONNECTIONS: tuple[ConnectionSpec, ...] = (
    ConnectionSpec("demand_token", "CSTACK_DEMAND_TOKEN", False, 32, "demand", "Demand ingress bearer token"),
    ConnectionSpec("delivery_token", "CSTACK_DELIVERY_TOKEN", False, 32, "delivery", "Delivery ingress bearer token"),
    ConnectionSpec("sensors_token", "CSTACK_SENSORS_TOKEN", False, 32, "sensors", "Sensors ingress bearer token"),
    ConnectionSpec("ci_token", "CSTACK_CI_TOKEN", False, 32, "ci", "CI ingress bearer token"),
    ConnectionSpec("github_token", "CSTACK_GITHUB_TOKEN", False, 32, "github", "GitHub PR bridge bearer token"),
    ConnectionSpec("monitor_token", "CSTACK_MONITOR_TOKEN", False, 32, "monitor", "Monitor ingress bearer token"),
    ConnectionSpec("release_token", "CSTACK_RELEASE_TOKEN", False, 32, "release", "Release ingress bearer token"),
    ConnectionSpec("billing_token", "CSTACK_BILLING_TOKEN", False, 32, "billing", "Billing webhook bearer token"),
    ConnectionSpec("human_token", "CSTACK_HUMAN_TOKEN", False, 32, "human", "Operator approval bearer token"),
    ConnectionSpec("clock_token", "CSTACK_CLOCK_TOKEN", False, 32, "clock", "Scheduler clock bearer token"),
    ConnectionSpec("webhook_secret", "CSTACK_WEBHOOK_SECRET", False, 16, "billing", "HMAC webhook verification secret"),
)


def check_connections(
    specs: Sequence[ConnectionSpec] = DEFAULT_CONNECTIONS,
    env: Mapping[str, str] | None = None,
) -> dict[str, object]:
    """Return status report with env var names only — never raw values."""
    source = os.environ if env is None else env
    items: list[dict[str, object]] = []
    seen_tokens: dict[str, str] = {}
    duplicate_vars: list[str] = []
    missing_required: list[str] = []
    invalid: list[str] = []

    for spec in specs:
        raw = source.get(spec.env_var)
        if not raw:
            status = "missing"
            if spec.required:
                missing_required.append(spec.env_var)
        elif len(raw) < spec.min_length:
            status = "invalid_length"
            invalid.append(spec.env_var)
        else:
            status = "configured"
            if spec.env_var.endswith("_TOKEN"):
                if raw in seen_tokens:
                    status = "duplicate"
                    duplicate_vars.append(spec.env_var)
                else:
                    seen_tokens[raw] = spec.env_var
        items.append(
            {
                "name": spec.name,
                "env_var": spec.env_var,
                "role": spec.role,
                "required": spec.required,
                "status": status,
                "description": spec.description,
            }
        )

    return {
        "ok": not missing_required and not invalid and not duplicate_vars,
        "missing_required": missing_required,
        "invalid": invalid,
        "duplicate": duplicate_vars,
        "connections": items,
    }
