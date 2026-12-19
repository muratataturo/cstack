"""Scoped Policy-as-Code loader and boot-time invariant validator.

Policies are partitioned into independent hash scopes so harmless content
or research edits never invalidate pending Tier 2 human approvals:
- governance: authority tiers, anti-patterns, SoD rules
- economics: unit economics floors, capacity caps
- factories: workflow lifecycle policies, sensor cadence, L2L thresholds
- content: copy templates, playbooks, research notes
"""

from __future__ import annotations

import hashlib
import json
import pathlib
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from cstack.kernel.math import MathIntegrityError, to_decimal

POLICY_SCOPES: tuple[str, ...] = ("governance", "economics", "factories", "content")


class PolicyError(ValueError):
    """Raised when a workspace policy fails schema or invariant checks."""


def _sha256_dir(directory: pathlib.Path) -> str:
    h = hashlib.sha256()
    if not directory.is_dir():
        h.update(b"<empty>")
        return h.hexdigest()[:16]
    files = sorted(p for p in directory.rglob("*") if p.is_file() and not p.name.startswith("."))
    if not files:
        h.update(b"<empty>")
        return h.hexdigest()[:16]
    for path in files:
        rel = path.relative_to(directory).as_posix().encode("utf-8")
        h.update(rel)
        h.update(b"\0")
        h.update(path.read_bytes())
        h.update(b"\0")
    return h.hexdigest()[:16]


def _load_json(path: pathlib.Path) -> dict[str, Any]:
    if not path.is_file():
        raise PolicyError(f"missing required policy file: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise PolicyError(f"invalid JSON in {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise PolicyError(f"policy file must contain a JSON object: {path}")
    return data


@dataclass(frozen=True)
class Policy:
    root: pathlib.Path
    company: dict[str, Any]
    authority_tiers: dict[str, Any]
    unit_economics: dict[str, Any]
    anti_patterns: dict[str, Any]
    scope_hashes: dict[str, str]
    version: str
    action_tiers: dict[str, int] = field(default_factory=dict)

    @classmethod
    def load(cls, root: pathlib.Path | str) -> "Policy":
        base = pathlib.Path(root).resolve()
        company = _load_json(base / "company.json")
        authority = _load_json(base / "governance" / "authority_tiers.json")
        anti_patterns = _load_json(base / "governance" / "anti_patterns.json")
        economics = _load_json(base / "economics" / "unit_economics.json")

        action_tiers: dict[str, int] = {}
        for tier_key, tier_num in (("tier0", 0), ("tier1", 1), ("tier2", 2)):
            entries = authority.get(tier_key, [])
            if not isinstance(entries, list):
                raise PolicyError(f"authority_tiers.{tier_key} must be a list")
            for action in entries:
                if not isinstance(action, str) or not action.strip():
                    raise PolicyError(f"invalid action name in {tier_key}: {action!r}")
                if action in action_tiers:
                    raise PolicyError(f"action {action!r} listed in multiple authority tiers")
                action_tiers[action] = tier_num

        if not action_tiers:
            raise PolicyError("authority_tiers must define at least one action")

        override_hours = authority.get("tier1_override_hours", 24)
        approval_ttl_hours = authority.get("tier2_approval_ttl_hours", 168)
        if not isinstance(override_hours, int) or override_hours <= 0:
            raise PolicyError("authority_tiers.tier1_override_hours must be a positive int")
        if not isinstance(approval_ttl_hours, int) or approval_ttl_hours <= 0:
            raise PolicyError("authority_tiers.tier2_approval_ttl_hours must be a positive int")

        try:
            min_gm = to_decimal(economics.get("min_gross_margin"))
            max_var_share = to_decimal(economics.get("max_variable_cost_share"))
            min_ltv_cac = to_decimal(economics.get("min_ltv_cac"))
        except MathIntegrityError as exc:
            raise PolicyError(f"unit_economics invariant invalid: {exc}") from exc

        assert min_gm is not None and max_var_share is not None and min_ltv_cac is not None
        if not (Decimal("0") < min_gm <= Decimal("1")):
            raise PolicyError("unit_economics.min_gross_margin must be in (0, 1]")
        if not (Decimal("0") <= max_var_share < Decimal("1")):
            raise PolicyError("unit_economics.max_variable_cost_share must be in [0, 1)")
        if min_ltv_cac < Decimal("1"):
            raise PolicyError("unit_economics.min_ltv_cac must be >= 1")

        max_weekly_builds = economics.get("max_weekly_builds", 3)
        if not isinstance(max_weekly_builds, int) or max_weekly_builds <= 0:
            raise PolicyError("unit_economics.max_weekly_builds must be a positive int")

        max_exc_days = anti_patterns.get("max_exception_days", 30)
        if not isinstance(max_exc_days, int) or max_exc_days <= 0:
            raise PolicyError("anti_patterns.max_exception_days must be a positive int")
        for exc_item in anti_patterns.get("exceptions", []):
            if not isinstance(exc_item, dict) or not exc_item.get("expires_at"):
                raise PolicyError("every anti_patterns.exceptions entry must define expires_at")

        # Validate optional factories/ JSON files parse cleanly if present.
        factories_dir = base / "factories"
        if factories_dir.is_dir():
            for jf in sorted(factories_dir.glob("*.json")):
                _load_json(jf)

        scope_hashes = {scope: _sha256_dir(base / scope) for scope in POLICY_SCOPES}
        combined = hashlib.sha256(
            json.dumps(
                {"company": company.get("id"), "scopes": scope_hashes},
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()[:16]

        return cls(
            root=base,
            company=company,
            authority_tiers=authority,
            unit_economics=economics,
            anti_patterns=anti_patterns,
            scope_hashes=scope_hashes,
            version=combined,
            action_tiers=action_tiers,
        )

    def tier_for(self, action: str) -> int:
        if action not in self.action_tiers:
            # Fail-closed: unknown actions require Tier 2 human approval.
            return 2
        return self.action_tiers[action]

    @property
    def tier1_override_hours(self) -> int:
        return int(self.authority_tiers.get("tier1_override_hours", 24))

    @property
    def tier2_approval_ttl_hours(self) -> int:
        return int(self.authority_tiers.get("tier2_approval_ttl_hours", 168))

    def approval_binding_scopes(self, scope_keys: tuple[str, ...] = ("governance", "economics")) -> dict[str, str]:
        return {k: self.scope_hashes[k] for k in scope_keys if k in self.scope_hashes}

    def scopes_match(self, recorded: dict[str, str]) -> bool:
        return all(self.scope_hashes.get(k) == v for k, v in recorded.items())

    def summary(self) -> dict[str, Any]:
        return {
            "company_id": self.company.get("id"),
            "company_name": self.company.get("name"),
            "version": self.version,
            "scope_hashes": dict(self.scope_hashes),
            "tier_counts": {
                "tier0": len(self.authority_tiers.get("tier0", [])),
                "tier1": len(self.authority_tiers.get("tier1", [])),
                "tier2": len(self.authority_tiers.get("tier2", [])),
            },
        }


DEFAULT_COMPANY: dict[str, Any] = {
    "schema_version": "cstack.company/v1",
    "id": "demo-company",
    "name": "Demo Company",
    "currency": "JPY",
    "timezone": "Asia/Tokyo",
}

DEFAULT_AUTHORITY_TIERS: dict[str, Any] = {
    "tier1_override_hours": 24,
    "tier2_approval_ttl_hours": 168,
    "tier0": [
        "qualify",
        "analyze",
        "verify",
        "build",
        "canary",
        "rollout",
        "rollback",
        "learning_pr",
        "record_insight",
    ],
    "tier1": [
        "outreach",
        "pitch",
        "reminder",
        "spec",
        "experiment",
    ],
    "tier2": [
        "close",
        "price",
        "priority",
        "pivot",
        "legal",
        "fixed_cost",
        "architecture",
        "exception",
        "strategy",
        "constitution",
        "review_merge",
        "special_terms",
        "l3_promote",
    ],
}

DEFAULT_ANTI_PATTERNS: dict[str, Any] = {
    "max_exception_days": 30,
    "forbidden_actions": [
        "auto_deploy_without_gate",
        "unconsented_data_processing",
        "bypass_ci",
    ],
    "required_consent_tags": [],
    "exceptions": [],
}

DEFAULT_UNIT_ECONOMICS: dict[str, Any] = {
    "min_gross_margin": "0.70",
    "max_variable_cost_share": "0.30",
    "min_ltv_cac": "3",
    "max_weekly_builds": 3,
    "cash_runway_alert_months": 3,
}


def init_workspace(target: pathlib.Path | str, *, company_id: str = "demo-company", name: str = "Demo Company") -> Policy:
    """Scaffold a minimal, valid cstack workspace directory."""
    base = pathlib.Path(target).resolve()
    for sub in POLICY_SCOPES:
        (base / sub).mkdir(parents=True, exist_ok=True)
    company = dict(DEFAULT_COMPANY, id=company_id, name=name)
    files = {
        base / "company.json": company,
        base / "governance" / "authority_tiers.json": DEFAULT_AUTHORITY_TIERS,
        base / "governance" / "anti_patterns.json": DEFAULT_ANTI_PATTERNS,
        base / "economics" / "unit_economics.json": DEFAULT_UNIT_ECONOMICS,
    }
    for path, content in files.items():
        if not path.exists():
            path.write_text(json.dumps(content, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    readme = base / "content" / "notes.md"
    if not readme.exists():
        readme.write_text("# Content Scope\n\nEdits here never invalidate pending Tier 2 approvals.\n", encoding="utf-8")
    return Policy.load(base)
