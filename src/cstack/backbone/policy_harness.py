"""Management Policy Harness (MP-* block/warn rules x System-1 -> System-2 promotion circuit)."""

from __future__ import annotations

import json
import pathlib
from dataclasses import dataclass
from typing import Any, Callable, Mapping, Optional, Sequence

from cstack.kernel.ledger import DecisionLedger

RuleCheckFn = Callable[[Mapping[str, Any]], tuple[bool, str]]


@dataclass(frozen=True)
class PolicyRule:
    rule_id: str
    title: str
    severity: str  # block | warn
    description: str
    check: Optional[RuleCheckFn] = None


def _default_rules() -> list[PolicyRule]:
    return [
        PolicyRule(
            "MP-01",
            "No secrets or raw PII in repo/audit payloads",
            "block",
            "Block secrets, tokens, emails, and raw PII inside tracked files or audit envelopes.",
            lambda ctx: (not bool(ctx.get("pii_findings")), f"findings={len(ctx.get('pii_findings', []))}"),
        ),
        PolicyRule(
            "MP-02",
            "License & dependency hygiene",
            "block",
            "Block forbidden copyleft/disallowed dependencies.",
            lambda ctx: (not bool(ctx.get("forbidden_deps")), f"forbidden={ctx.get('forbidden_deps', [])}"),
        ),
        PolicyRule(
            "MP-03",
            "Pricing SSOT hash match",
            "block",
            "Require proposal/billing bundles to match pinned pricing SSOT SHA-256.",
            lambda ctx: (
                ctx.get("pricing_hash_match") is not False,
                "pricing SSOT matched" if ctx.get("pricing_hash_match") is not False else "pricing SSOT drift",
            ),
        ),
        PolicyRule(
            "MP-04",
            "Unit economics floor",
            "block",
            "Fail closed when gross margin or per-unit cost cap breaches floor.",
            lambda ctx: (
                ctx.get("economics_ok") is not False,
                "economics ok" if ctx.get("economics_ok") is not False else "economics floor breached",
            ),
        ),
        PolicyRule(
            "MP-05",
            "Zero emoji in executive UI",
            "warn",
            "Keep executive cockpit monochrome and emoji-free.",
            lambda ctx: (not bool(ctx.get("ui_emoji_found")), "ui clean" if not ctx.get("ui_emoji_found") else "emoji found"),
        ),
        PolicyRule(
            "MP-06",
            "Independent verification & SoD",
            "block",
            "Require author != reviewer and requester != approver.",
            lambda ctx: (
                ctx.get("sod_ok") is not False,
                "SoD ok" if ctx.get("sod_ok") is not False else "SoD violation",
            ),
        ),
        PolicyRule(
            "MP-07",
            "No auto-deploy without human gate",
            "block",
            "Production deployment always requires human approval gate.",
            lambda ctx: (not bool(ctx.get("auto_deploy")), "human gate enforced" if not ctx.get("auto_deploy") else "auto_deploy forbidden"),
        ),
        PolicyRule(
            "MP-08",
            "Fixed-cost hygiene review",
            "warn",
            "Surface idle or unowned recurring cloud/SaaS costs.",
            lambda ctx: (
                ctx.get("fixed_cost_hygiene_ok") is not False,
                "fixed cost green" if ctx.get("fixed_cost_hygiene_ok") is not False else "fixed cost review needed",
            ),
        ),
        PolicyRule(
            "MP-09",
            "Legal avoidance-by-design & versioned report drift gate",
            "block",
            "Require LA-* pre-flight assessment and synced hash-chained avoidance report with zero source drift.",
            lambda ctx: (
                ctx.get("legal_avoidance_ok") is not False,
                "legal avoidance synced" if ctx.get("legal_avoidance_ok") is not False else "legal avoidance drift or chain failure",
            ),
        ),
        PolicyRule(
            "MP-10",
            "Adversarial validation & cross-channel deliverable parity gate",
            "block",
            "Require independent adversarial validation and synced cross-channel deliverable parity/count checks before publish.",
            lambda ctx: (
                ctx.get("deliverable_feedback_ok") is not False,
                "deliverable feedback synced" if ctx.get("deliverable_feedback_ok") is not False else "deliverable parity or adversarial gate failed",
            ),
        ),
    ]


class PolicyHarness:
    """Evaluates active MP-* rules and tracks System-1 -> System-2 decision promotion state."""

    def __init__(
        self,
        *,
        rules: Optional[Sequence[PolicyRule]] = None,
        ledger: Optional[DecisionLedger] = None,
        promotions_path: Optional[pathlib.Path | str] = None,
    ) -> None:
        self.rules = list(rules) if rules is not None else _default_rules()
        self.ledger = ledger
        self.promotions_path = pathlib.Path(promotions_path) if promotions_path else None

    def evaluate(self, context: Mapping[str, Any]) -> dict[str, Any]:
        results: list[dict[str, Any]] = []
        blocked = 0
        warned = 0
        for rule in self.rules:
            ok, detail = (rule.check(context) if rule.check else (True, "manual_rule"))
            if not ok:
                if rule.severity == "block":
                    blocked += 1
                else:
                    warned += 1
            results.append(
                {
                    "rule_id": rule.rule_id,
                    "title": rule.title,
                    "severity": rule.severity,
                    "ok": ok,
                    "detail": detail,
                }
            )
        return {
            "ok": blocked == 0,
            "rule_count": len(results),
            "block_rules": sum(1 for r in self.rules if r.severity == "block"),
            "warn_rules": sum(1 for r in self.rules if r.severity == "warn"),
            "blocked": blocked,
            "warned": warned,
            "results": results,
        }

    def _read_promotions(self) -> dict[str, str]:
        if not self.promotions_path or not self.promotions_path.is_file():
            return {}
        data = json.loads(self.promotions_path.read_text(encoding="utf-8"))
        return {str(k): str(v) for k, v in data.items()}

    def promote_decision(self, *, decision_id: str, rule_id: str) -> dict[str, Any]:
        """Mark a System-1 decision as promoted into a deterministic System-2 policy rule."""
        if not self.promotions_path:
            raise ValueError("promotions_path not configured")
        data = self._read_promotions()
        data[decision_id] = rule_id
        self.promotions_path.parent.mkdir(parents=True, exist_ok=True)
        self.promotions_path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        return {"ok": True, "decision_id": decision_id, "promoted_to": rule_id}

    def promotion_status(self) -> dict[str, Any]:
        """Report promoted vs unpromoted System-1 decisions (confirm -> promoted circuit)."""
        if not self.ledger:
            return {"ok": True, "total_decisions": 0, "promoted_count": 0, "unpromoted": []}
        ok, err, _ = self.ledger.verify()
        entries = self.ledger.read_all()
        promotions = self._read_promotions()
        decisions = [e["record"] for e in entries if e.get("record", {}).get("kind") == "system1_decision"]
        unpromoted: list[str] = []
        for d in decisions:
            did = str(d.get("decision_id", ""))
            if did and did not in promotions:
                unpromoted.append(did)
        return {
            "ok": ok,
            "chain_error": err,
            "total_decisions": len(decisions),
            "promoted_count": len(decisions) - len(unpromoted),
            "unpromoted_count": len(unpromoted),
            "unpromoted": unpromoted,
            "promotions": promotions,
        }
