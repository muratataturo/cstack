"""Derives live flywheel KPI metrics strictly from SQLite records (actuals vs null)."""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any, Optional

from cstack.kernel.bus import Bus
from cstack.kernel.ledger import DecisionLedger
from cstack.kernel.math import gross_margin, safe_sum_decimal, to_decimal


def _rate(num: int, den: int) -> Optional[str]:
    if den <= 0:
        return None
    return str((Decimal(num) / Decimal(den)).quantize(Decimal("0.0001")))


def derive_metrics_from_db(bus: Bus, *, ledger: Optional[DecisionLedger] = None) -> dict[str, Optional[str]]:
    """Compute real operational KPIs straight from SQLite. Unobserved axes stay None."""
    conn = bus.connection

    # Economics from immutable journal.
    rev_rows = [r[0] for r in conn.execute("SELECT amount_decimal FROM journal WHERE account_type = 'revenue'").fetchall()]
    cogs_rows = [r[0] for r in conn.execute("SELECT amount_decimal FROM journal WHERE account_type = 'cogs'").fetchall()]
    rev_total = safe_sum_decimal(rev_rows) if rev_rows else None
    cogs_total = safe_sum_decimal(cogs_rows) if cogs_rows else None
    gm = gross_margin(rev_total, cogs_total) if (rev_total is not None and cogs_total is not None) else None

    # Demand qualification rate from events.
    leads_cap = conn.execute("SELECT COUNT(*) FROM events WHERE kind = 'lead.captured'").fetchone()[0]
    leads_qual = conn.execute("SELECT COUNT(*) FROM events WHERE kind = 'lead.qualified'").fetchone()[0]
    lead_qual_rate = _rate(leads_qual, leads_cap)

    # Delivery CI / benchmark pass rate.
    bm_rows = conn.execute("SELECT payload_json FROM events WHERE kind = 'delivery.benchmark_recorded'").fetchall()
    bm_pass = 0
    for row in bm_rows:
        p = json.loads(row[0])
        if p.get("passed") is True:
            bm_pass += 1
    ci_pass_rate = _rate(bm_pass, len(bm_rows))

    # Reliability & outbox / policy invalidation rates.
    total_obx = conn.execute("SELECT COUNT(*) FROM outbox").fetchone()[0]
    dead_obx = conn.execute("SELECT COUNT(*) FROM outbox WHERE status = 'dead'").fetchone()[0]
    outbox_dead_rate = _rate(dead_obx, total_obx)

    cancelled_pol = conn.execute(
        "SELECT COUNT(*) FROM outbox WHERE status = 'cancelled' AND last_error LIKE '%policy_scope%'"
    ).fetchone()[0]
    total_apr = conn.execute("SELECT COUNT(*) FROM approvals").fetchone()[0]
    inv_apr = conn.execute("SELECT COUNT(*) FROM approvals WHERE status = 'invalidated'").fetchone()[0]
    policy_invalidation_rate = _rate(cancelled_pol + inv_apr, total_obx + total_apr)

    # Inter-module handoff reliability.
    total_hnd = conn.execute("SELECT COUNT(*) FROM handoffs").fetchone()[0]
    unverified_hnd = conn.execute(
        "SELECT COUNT(*) FROM handoffs WHERE status IN ('pending', 'breached', 'blocked')"
    ).fetchone()[0]
    handoff_unverified_rate = _rate(unverified_hnd, total_hnd)

    # Consent gate enforcement telemetry.
    total_consent = conn.execute("SELECT COUNT(*) FROM consent_events").fetchone()[0]
    leaked_consent = conn.execute("SELECT COUNT(*) FROM consent_events WHERE outcome = 'leaked'").fetchone()[0]
    consent_gate_leakage = _rate(leaked_consent, total_consent)

    # SoD violation count (approvals where requester == approver — should always be 0).
    sod_violations = conn.execute(
        "SELECT COUNT(*) FROM approvals WHERE approver IS NOT NULL AND requester = approver"
    ).fetchone()[0]

    # Optional persistent learning experiment count if table exists.
    has_exp_table = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='learning_experiments'"
    ).fetchone()
    merged_experiments: Optional[str] = None
    if has_exp_table:
        merged_count = conn.execute(
            "SELECT COUNT(*) FROM learning_experiments WHERE status IN ('measuring', 'adopted', 'reverted')"
        ).fetchone()[0]
        merged_experiments = str(merged_count)

    # Optional ledger chain integrity.
    ledger_valid: Optional[str] = None
    if ledger is not None:
        ok, _err, count = ledger.verify()
        if count > 0:
            ledger_valid = "1" if ok else "0"

    return {
        "gross_margin": str(gm) if gm is not None else None,
        "lead_qual_rate": lead_qual_rate,
        "ci_pass_rate": ci_pass_rate,
        "outbox_dead_rate": outbox_dead_rate,
        "policy_invalidation_rate": policy_invalidation_rate,
        "handoff_unverified_rate": handoff_unverified_rate,
        "consent_gate_leakage": consent_gate_leakage,
        "merged_experiments": merged_experiments,
        "sod_violations": str(sod_violations) if total_apr > 0 else None,
        "ledger_valid": ledger_valid,
        # Explicitly None until backed by dedicated cohort/treasury sources:
        "ltv_cac": None,
        "runway_months": None,
        "regression_delta": None,
        "clean_l2l_windows": None,
    }
