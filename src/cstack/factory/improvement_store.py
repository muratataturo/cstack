"""Persistent SQLite store for per-module self-improvement, L2L cycles, handoff optimizer, and adaptive retry budgets."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import sqlite3
from decimal import Decimal
from typing import Any, Optional

from cstack.factory.l2l import evaluate_l2l_feedforward
from cstack.factory.learning import VALID_OUTCOMES, LearningCompiler
from cstack.kernel.bus import Bus
from cstack.kernel.contracts import canonical_json, utc_now_iso
from cstack.kernel.math import to_decimal

IMPROVEMENT_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS learning_outcomes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_id TEXT NOT NULL,
    side TEXT NOT NULL,
    pattern TEXT NOT NULL,
    outcome TEXT NOT NULL,
    annual_impact TEXT NOT NULL,
    evidence_ref TEXT NOT NULL,
    recorded_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS learning_experiments (
    experiment_id TEXT PRIMARY KEY,
    side TEXT NOT NULL,
    pattern TEXT NOT NULL,
    target_file TEXT NOT NULL,
    content_sha256 TEXT NOT NULL,
    patch_preview_json TEXT NOT NULL,
    status TEXT NOT NULL, -- pr_proposed | measuring | adopted | reverted
    count INTEGER NOT NULL,
    annual_impact TEXT NOT NULL,
    measurement_days INTEGER NOT NULL,
    baseline_metric TEXT,
    observed_metric TEXT,
    measure_started_at TEXT,
    measure_ends_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS l2l_targets (
    target_id TEXT PRIMARY KEY,
    metric_key TEXT NOT NULL,
    target_value TEXT NOT NULL,
    higher_is_better INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL, -- open | frozen | closed
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS l2l_plans (
    plan_id TEXT PRIMARY KEY,
    target_id TEXT NOT NULL,
    forecast_value TEXT NOT NULL,
    adjusted_forecast TEXT,
    stress_status TEXT NOT NULL, -- ready | revise | recheck
    actual_value TEXT,
    forecast_error TEXT,
    evidence_ref TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (target_id) REFERENCES l2l_targets(target_id)
);

CREATE TABLE IF NOT EXISTS improvement_cards (
    card_id TEXT PRIMARY KEY,
    category TEXT NOT NULL, -- handoff_gap | dlq | consent_block | policy_churn | experiment_decision
    module_pair TEXT NOT NULL,
    severity TEXT NOT NULL, -- info | warn | critical
    summary TEXT NOT NULL,
    suggested_action TEXT NOT NULL,
    evidence_ref TEXT NOT NULL,
    status TEXT NOT NULL, -- open | resolved
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS retry_budget (
    module TEXT PRIMARY KEY,
    max_retries INTEGER NOT NULL,
    base_backoff_seconds INTEGER NOT NULL,
    failure_rate TEXT NOT NULL,
    throttled INTEGER NOT NULL,
    updated_at TEXT NOT NULL
);
"""


def ensure_improvement_schema(conn: sqlite3.Connection) -> None:
    """Create improvement tables idempotently without triggering executescript's implicit COMMIT."""
    for statement in IMPROVEMENT_SCHEMA_SQL.split(";"):
        stmt = statement.strip()
        if stmt:
            conn.execute(stmt)


class ImprovementStore:
    """Durable engine for module self-improvement, L2L feedback, and intermediate handoff tuning."""

    def __init__(self, bus: Bus, *, compiler: Optional[LearningCompiler] = None) -> None:
        self.bus = bus
        self.conn = bus.connection
        self.compiler = compiler or LearningCompiler()
        ensure_improvement_schema(self.conn)

    def record_outcome(
        self,
        *,
        entity_id: str,
        side: str,
        pattern: str,
        outcome: str,
        annual_impact: str = "0",
        evidence_ref: str = "",
        conn: Optional[sqlite3.Connection] = None,
    ) -> dict[str, Any]:
        c = conn or self.conn
        ensure_improvement_schema(c)
        otype = outcome.upper()
        if otype not in VALID_OUTCOMES:
            raise ValueError(f"unsupported learning outcome: {otype!r}")
        impact_d = to_decimal(annual_impact) or Decimal("0")
        now = utc_now_iso()
        c.execute(
            """
            INSERT INTO learning_outcomes (entity_id, side, pattern, outcome, annual_impact, evidence_ref, recorded_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (entity_id, side, pattern, otype, str(impact_d), evidence_ref or f"out:{entity_id}", now),
        )
        return {"ok": True, "side": side, "pattern": pattern, "outcome": otype, "annual_impact": str(impact_d)}

    def compile_and_persist_proposals(self, *, conn: Optional[sqlite3.Connection] = None) -> list[dict[str, Any]]:
        c = conn or self.conn
        ensure_improvement_schema(c)
        rows = c.execute(
            "SELECT side, pattern, outcome, annual_impact FROM learning_outcomes ORDER BY id ASC"
        ).fetchall()
        outcomes = [dict(r) for r in rows]
        proposals = self.compiler.compile_proposals(outcomes)
        now = utc_now_iso()
        persisted: list[dict[str, Any]] = []
        for p in proposals:
            patch_preview = {
                "file": p["target_file"],
                "op": "upsert_experiment",
                "experiment_id": p["experiment_id"],
                "pattern": p["pattern"],
                "content_sha256": p["content_sha256"],
            }
            cur = c.execute(
                """
                INSERT OR IGNORE INTO learning_experiments (
                    experiment_id, side, pattern, target_file, content_sha256, patch_preview_json,
                    status, count, annual_impact, measurement_days, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'pr_proposed', ?, ?, ?, ?, ?)
                """,
                (
                    p["experiment_id"],
                    p["side"],
                    p["pattern"],
                    p["target_file"],
                    p["content_sha256"],
                    canonical_json(patch_preview),
                    int(p["count"]),
                    str(p["annual_impact"]),
                    int(p["measurement_days"]),
                    now,
                    now,
                ),
            )
            if cur.rowcount > 0:
                persisted.append({**p, "patch_preview": patch_preview})
        return persisted

    def reconcile_merged_experiment(
        self,
        *,
        experiment_id: str,
        merged_content_sha256: str,
        baseline_metric: Optional[str] = None,
        merged_at: Optional[dt.datetime] = None,
        conn: Optional[sqlite3.Connection] = None,
    ) -> dict[str, Any]:
        c = conn or self.conn
        ensure_improvement_schema(c)
        row = c.execute(
            "SELECT * FROM learning_experiments WHERE experiment_id = ?",
            (experiment_id,),
        ).fetchone()
        if row is None:
            return {"ok": False, "status": "not_found", "clock_started": False}
        rec = self.compiler.reconcile_merge(
            dict(row),
            pr_merged=True,
            merged_content_sha256=merged_content_sha256,
            merged_at=merged_at,
        )
        if not rec["clock_started"]:
            return {"ok": False, **rec}
        c.execute(
            """
            UPDATE learning_experiments
            SET status = 'measuring', baseline_metric = ?, measure_started_at = ?, measure_ends_at = ?, updated_at = ?
            WHERE experiment_id = ?
            """,
            (baseline_metric, rec["measure_started_at"], rec["measure_ends_at"], utc_now_iso(), experiment_id),
        )
        return {"ok": True, **rec}

    def finalize_experiment(
        self,
        *,
        experiment_id: str,
        observed_metric: str,
        higher_is_better: bool = True,
    ) -> dict[str, Any]:
        row = self.conn.execute(
            "SELECT * FROM learning_experiments WHERE experiment_id = ?",
            (experiment_id,),
        ).fetchone()
        if row is None:
            raise ValueError(f"experiment not found: {experiment_id!r}")
        if row["status"] != "measuring":
            raise ValueError(f"experiment {experiment_id!r} is not measuring (status={row['status']!r})")
        dec = self.compiler.decide_experiment(
            experiment_id=experiment_id,
            baseline_metric=row["baseline_metric"],
            observed_metric=observed_metric,
            higher_is_better=higher_is_better,
        )
        if dec["decision"] == "hold_unmeasured":
            return {"ok": False, **dec}
        new_status = "adopted" if dec["decision"] == "adopt_pr" else "reverted"
        now = utc_now_iso()
        with self.bus.transaction() as c:
            c.execute(
                """
                UPDATE learning_experiments
                SET status = ?, observed_metric = ?, updated_at = ?
                WHERE experiment_id = ?
                """,
                (new_status, str(observed_metric), now, experiment_id),
            )
            self._upsert_card(
                c,
                card_id="imp-" + hashlib.sha256(f"exp:{experiment_id}:{new_status}".encode()).hexdigest()[:12],
                category="experiment_decision",
                module_pair=f"learning->{row['side']}",
                severity="info" if new_status == "adopted" else "warn",
                summary=f"Experiment {experiment_id} ({row['pattern']}) -> {new_status}",
                suggested_action=f"Open {dec['decision']} for {row['target_file']}",
                evidence_ref=f"exp:{experiment_id}",
            )
        return {"ok": True, "status": new_status, **dec}

    def set_l2l_target(
        self,
        *,
        target_id: str,
        metric_key: str,
        target_value: str,
        higher_is_better: bool = True,
        conn: Optional[sqlite3.Connection] = None,
    ) -> dict[str, Any]:
        c = conn or self.conn
        ensure_improvement_schema(c)
        val = to_decimal(target_value)
        assert val is not None
        now = utc_now_iso()
        c.execute(
            """
            INSERT INTO l2l_targets (target_id, metric_key, target_value, higher_is_better, status, created_at)
            VALUES (?, ?, ?, ?, 'open', ?)
            ON CONFLICT(target_id) DO UPDATE SET
                metric_key = excluded.metric_key,
                target_value = excluded.target_value,
                higher_is_better = excluded.higher_is_better
            """,
            (target_id, metric_key, str(val), int(higher_is_better), now),
        )
        return {"ok": True, "target_id": target_id, "metric_key": metric_key, "target_value": str(val)}

    def submit_l2l_plan(
        self,
        *,
        plan_id: str,
        target_id: str,
        forecast_value: str,
        evidence_ref: str = "",
        conn: Optional[sqlite3.Connection] = None,
    ) -> dict[str, Any]:
        c = conn or self.conn
        ensure_improvement_schema(c)
        trow = c.execute("SELECT * FROM l2l_targets WHERE target_id = ?", (target_id,)).fetchone()
        if trow is None:
            raise ValueError(f"L2L target not found: {target_id!r}")
        # Gather real prior forecast errors for the SAME metric_key!
        err_rows = c.execute(
            """
            SELECT p.forecast_error
            FROM l2l_plans p
            JOIN l2l_targets t ON t.target_id = p.target_id
            WHERE t.metric_key = ? AND p.forecast_error IS NOT NULL
            ORDER BY p.created_at DESC LIMIT 10
            """,
            (trow["metric_key"],),
        ).fetchall()
        prior_errors = [r[0] for r in err_rows]
        stress = evaluate_l2l_feedforward(
            target_value=trow["target_value"],
            forecast_value=forecast_value,
            prior_forecast_errors=prior_errors,
            higher_is_better=bool(trow["higher_is_better"]),
        )
        now = utc_now_iso()
        c.execute(
            """
            INSERT INTO l2l_plans (
                plan_id, target_id, forecast_value, adjusted_forecast, stress_status, evidence_ref, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                plan_id,
                target_id,
                str(forecast_value),
                stress.get("adjusted_forecast"),
                stress["status"],
                evidence_ref or f"plan:{plan_id}",
                now,
            ),
        )
        if stress["status"] == "ready":
            c.execute("UPDATE l2l_targets SET status = 'frozen' WHERE target_id = ?", (target_id,))
        return {"ok": True, "plan_id": plan_id, "target_id": target_id, **stress}

    def record_l2l_outcome(self, *, plan_id: str, actual_value: str) -> dict[str, Any]:
        row = self.conn.execute("SELECT * FROM l2l_plans WHERE plan_id = ?", (plan_id,)).fetchone()
        if row is None:
            raise ValueError(f"L2L plan not found: {plan_id!r}")
        actual = to_decimal(actual_value)
        forecast = to_decimal(row["forecast_value"])
        assert actual is not None and forecast is not None
        err = actual - forecast
        with self.bus.transaction() as c:
            c.execute(
                "UPDATE l2l_plans SET actual_value = ?, forecast_error = ? WHERE plan_id = ?",
                (str(actual), str(err), plan_id),
            )
            c.execute("UPDATE l2l_targets SET status = 'closed' WHERE target_id = ?", (row["target_id"],))
        return {"ok": True, "plan_id": plan_id, "actual_value": str(actual), "forecast_error": str(err)}

    def _upsert_card(
        self,
        conn: sqlite3.Connection,
        *,
        card_id: str,
        category: str,
        module_pair: str,
        severity: str,
        summary: str,
        suggested_action: str,
        evidence_ref: str,
    ) -> bool:
        cur = conn.execute(
            """
            INSERT OR IGNORE INTO improvement_cards (
                card_id, category, module_pair, severity, summary, suggested_action, evidence_ref, status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'open', ?)
            """,
            (card_id, category, module_pair, severity, summary, suggested_action, evidence_ref, utc_now_iso()),
        )
        return cur.rowcount > 0

    def scan_intermediate_improvements(self) -> list[dict[str, Any]]:
        """Detect friction between modules (blocked/unverified handoffs, DLQ, consent blocks) idempotently."""
        created: list[dict[str, Any]] = []
        with self.bus.transaction() as c:
            # 1. Blocked or breached handoffs between modules.
            h_rows = c.execute(
                "SELECT handoff_id, from_module, to_module, status, reason FROM handoffs WHERE status IN ('blocked', 'breached')"
            ).fetchall()
            for r in h_rows:
                cid = "imp-" + hashlib.sha256(f"hnd:{r['handoff_id']}".encode()).hexdigest()[:12]
                summary = f"Handoff {r['status']}: {r['from_module']} -> {r['to_module']} ({r['reason'] or 'unspecified'})"
                if self._upsert_card(
                    c,
                    card_id=cid,
                    category="handoff_gap",
                    module_pair=f"{r['from_module']}->{r['to_module']}",
                    severity="critical" if r["status"] == "blocked" else "warn",
                    summary=summary,
                    suggested_action="Tighten contract preconditions or add upstream checklist",
                    evidence_ref=f"handoff:{r['handoff_id']}",
                ):
                    created.append({"card_id": cid, "category": "handoff_gap", "summary": summary})

            # 2. DLQ items.
            d_rows = c.execute("SELECT id, action, receiver, last_error FROM outbox WHERE status = 'dead'").fetchall()
            for r in d_rows:
                cid = "imp-" + hashlib.sha256(f"dlq:{r['id']}".encode()).hexdigest()[:12]
                err_cls = str(r["last_error"] or "unknown").split(":")[0]
                summary = f"Outbox DLQ ({err_cls}) on {r['action']} -> {r['receiver']}"
                if self._upsert_card(
                    c,
                    card_id=cid,
                    category="dlq",
                    module_pair=f"bus->{r['receiver']}",
                    severity="critical",
                    summary=summary,
                    suggested_action="Inspect receiver availability and review retry budget",
                    evidence_ref=f"outbox:{r['id']}",
                ):
                    created.append({"card_id": cid, "category": "dlq", "summary": summary})

            # 3. Consent blocks.
            c_rows = c.execute(
                "SELECT id, entity_id, action, missing_tags_json FROM consent_events WHERE outcome = 'blocked'"
            ).fetchall()
            for r in c_rows:
                cid = "imp-" + hashlib.sha256(f"consent:{r['id']}".encode()).hexdigest()[:12]
                summary = f"Consent gate blocked {r['action']} for {r['entity_id']}"
                if self._upsert_card(
                    c,
                    card_id=cid,
                    category="consent_block",
                    module_pair="demand->governance",
                    severity="warn",
                    summary=summary,
                    suggested_action="Collect required consent tags prior to closing request",
                    evidence_ref=f"consent:{r['id']}",
                ):
                    created.append({"card_id": cid, "category": "consent_block", "summary": summary})
        return created

    def compute_retry_budget(self, *, module: str, base_max_retries: int = 8) -> dict[str, Any]:
        """Adapt retry cap & backoff dynamically based on live failure rate for a module/receiver."""
        total = self.conn.execute("SELECT COUNT(*) FROM outbox WHERE receiver = ?", (module,)).fetchone()[0]
        failed = self.conn.execute(
            "SELECT COUNT(*) FROM outbox WHERE receiver = ? AND (status = 'dead' OR attempts >= 3)",
            (module,),
        ).fetchone()[0]
        rate = (Decimal(failed) / Decimal(total)).quantize(Decimal("0.0001")) if total else Decimal("0.0000")
        if rate >= Decimal("0.25"):
            max_retries = max(2, base_max_retries // 2)
            base_backoff = 60
            throttled = True
        elif rate >= Decimal("0.10"):
            max_retries = max(4, base_max_retries - 2)
            base_backoff = 20
            throttled = True
        else:
            max_retries = base_max_retries
            base_backoff = 2
            throttled = False
        now = utc_now_iso()
        with self.bus.transaction() as c:
            c.execute(
                """
                INSERT INTO retry_budget (module, max_retries, base_backoff_seconds, failure_rate, throttled, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(module) DO UPDATE SET
                    max_retries = excluded.max_retries,
                    base_backoff_seconds = excluded.base_backoff_seconds,
                    failure_rate = excluded.failure_rate,
                    throttled = excluded.throttled,
                    updated_at = excluded.updated_at
                """,
                (module, max_retries, base_backoff, str(rate), int(throttled), now),
            )
        return {
            "module": module,
            "total": total,
            "failed": failed,
            "failure_rate": str(rate),
            "max_retries": max_retries,
            "base_backoff_seconds": base_backoff,
            "throttled": throttled,
        }

    def snapshot(self) -> dict[str, Any]:
        return {
            "outcomes_count": self.conn.execute("SELECT COUNT(*) FROM learning_outcomes").fetchone()[0],
            "experiments": [
                dict(r)
                for r in self.conn.execute("SELECT * FROM learning_experiments ORDER BY updated_at DESC LIMIT 30").fetchall()
            ],
            "l2l_targets": [
                dict(r)
                for r in self.conn.execute("SELECT * FROM l2l_targets ORDER BY created_at DESC LIMIT 20").fetchall()
            ],
            "l2l_plans": [
                dict(r)
                for r in self.conn.execute("SELECT * FROM l2l_plans ORDER BY created_at DESC LIMIT 20").fetchall()
            ],
            "improvement_cards": [
                dict(r)
                for r in self.conn.execute("SELECT * FROM improvement_cards ORDER BY created_at DESC LIMIT 30").fetchall()
            ],
            "retry_budgets": [
                dict(r)
                for r in self.conn.execute("SELECT * FROM retry_budget ORDER BY module ASC").fetchall()
            ],
        }
