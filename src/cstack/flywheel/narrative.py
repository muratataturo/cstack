"""Cognitive executive diagnosis engine translating raw OS telemetry into plain-language 4-axis reasoning.

Axes:
- legal: どの法務・契約・同意観点で止まっているか
- cost: どんなコスト・収益・財務上の問題または未計測リスクがあるか
- system: どんなシステム・信頼性・ガバナンス上の問題があるか
- customer: なぜ顧客ニーズや価値接続を満たせていないか
"""

from __future__ import annotations

from typing import Any, Mapping, Optional


def _axis_status(issues: list[dict[str, str]]) -> str:
    if any(i.get("severity") == "blocked" for i in issues):
        return "blocked"
    if any(i.get("severity") == "attention" for i in issues):
        return "attention"
    return "healthy"


def _status_label(status: str) -> str:
    return {
        "blocked": "停止要因あり",
        "attention": "要対処",
        "healthy": "健全",
    }.get(status, status)


def build_cognitive_diagnosis(snapshot: Mapping[str, Any]) -> dict[str, Any]:
    """Synthesize plain-language Japanese executive diagnosis across legal, cost, system, and customer axes."""
    fw = snapshot.get("flywheel") or {}
    gates = list(fw.get("gates") or [])
    gl = snapshot.get("goal_loop") or {}
    l1 = gl.get("flywheel_l1") or {}
    gap_audit = gl.get("gap_audit") or {}
    open_gaps = list(gap_audit.get("open_items") or [])
    factories = snapshot.get("factories") or {}
    handoffs = list(factories.get("handoffs") or [])
    dlq_cards = list(factories.get("dlq_cards") or [])
    l2l = snapshot.get("l2l") or {}
    l2l_health = l2l.get("health") or {}
    l2l_transition = l2l.get("transition") or {}
    imp = l2l.get("improvements") or {}
    imp_cards = list(imp.get("improvement_cards") or [])
    experiments = list(imp.get("experiments") or [])
    backbone = snapshot.get("backbone") or {}
    policy_harness = backbone.get("policy_harness") or {}
    promotions = backbone.get("promotions") or {}
    steering = backbone.get("steering") or {}
    ops = snapshot.get("corporate_ops") or {}
    fixed = ops.get("fixed_cost_hygiene") or {}
    res = snapshot.get("resilience") or {}
    statutory = res.get("statutory_calendar") or {}
    gtm = res.get("gtm_pipeline") or {}
    bcp = res.get("bcp_risks") or {}
    tp = snapshot.get("trust_pack") or {}
    approvals = list(snapshot.get("approvals") or [])
    pending_approvals = [a for a in approvals if a.get("status") == "pending"]
    eval_hygiene = gl.get("eval_hygiene") or {}

    # --- 1. 法務・契約・同意 (Legal) ---
    legal_issues: list[dict[str, str]] = []
    consent_blocked_hnd = [h for h in handoffs if h.get("status") == "blocked" and "consent" in str(h.get("reason", ""))]
    consent_cards = [c for c in imp_cards if c.get("category") == "consent_block"]
    if consent_blocked_hnd or consent_cards:
        n = max(len(consent_blocked_hnd), len(consent_cards))
        legal_issues.append(
            {
                "severity": "blocked",
                "problem": f"必須の同意タグ（データ処理同意・プライバシー通知等）が欠落した取引が {n} 件あり、後続処理への受け渡しを強制停止しています。",
                "impact": "このまま課金・解析に進むと個人情報保護・契約違反リスクが生じ、顧客への提供開始が止まります。",
                "next_action": "成約申請前に必須同意チェックリストを回収し、法務確認（Tier 2 承認）を通してから再開してください。",
                "evidence": f"consent_block={n}",
            }
        )
    for g in open_gaps:
        dom = str(g.get("domain", "")).lower()
        if any(k in dom for k in ("legal", "billing", "ip", "compliance")):
            sev = "blocked" if g.get("status") == "open" else "attention"
            legal_issues.append(
                {
                    "severity": sev,
                    "problem": f"{g.get('summary') or g.get('id')} が未完了（{g.get('status')}）です。",
                    "impact": "権利保護・利用規約・法定要件の裏付けが欠けたまま本番拡大することになります。",
                    "next_action": "弁護士レビューおよび必須同意・知財手続きを完了させ、ゲートを closed へ更新してください。",
                    "evidence": str(g.get("id", "gap")),
                }
            )
    overdue = int(statutory.get("overdue", 0) or 0)
    due30 = int(statutory.get("due_30d", 0) or 0)
    if overdue > 0 or due30 > 0:
        legal_issues.append(
            {
                "severity": "blocked" if overdue > 0 else "attention",
                "problem": f"法定期限の超過が {overdue} 件、30日以内の対応期限が {due30} 件あります。",
                "impact": "申告・契約更新・法定手続きの遅延はペナルティや対外信用の毀損に直結します。",
                "next_action": "期限の近い法定項目から担当者と完了予定日を確定してください。",
                "evidence": f"overdue={overdue}, due_30d={due30}",
            }
        )
    if tp and tp.get("ready_for_external_share") is False:
        legal_issues.append(
            {
                "severity": "attention",
                "problem": "対外共有用 Trust Pack の充足条件が未達です。",
                "impact": "大口顧客・エンタープライズのセキュリティ／法務審査を通過しにくくなります。",
                "next_action": "未達コントロールとセキュリティ監査レシートを補完してください。",
                "evidence": "trust_pack=not_ready",
            }
        )
    legal_status = _axis_status(legal_issues)
    legal_headline = (
        legal_issues[0]["problem"]
        if legal_issues
        else "必須同意・法定期限・Trust Pack に停止要因は検出されていません。"
    )

    # --- 2. コスト・収益・財務 (Cost) ---
    cost_issues: list[dict[str, str]] = []
    gm_gate = next((g for g in gates if g.get("metric") == "gross_margin"), None)
    if gm_gate and gm_gate.get("status") == "fail":
        cost_issues.append(
            {
                "severity": "blocked",
                "problem": f"粗利率が目標 {gm_gate.get('target')} を下回っています（実績 {gm_gate.get('actual')}）。",
                "impact": "売上が増えるほど利益率が削られ、再投資余力が圧迫されます。",
                "next_action": "原価構成・API/推論単価・価格設定を見直し、粗利下限を回復するまで非コスト削減案件を抑制してください。",
                "evidence": f"gm={gm_gate.get('actual')}/{gm_gate.get('target')}",
            }
        )
    if fixed.get("over_cap") or fixed.get("unowned_costs") or fixed.get("idle_costs"):
        reasons: list[str] = []
        if fixed.get("over_cap"):
            reasons.append("月額固定費上限を超過")
        if fixed.get("unowned_costs"):
            reasons.append(f"責任者未設定 {len(fixed['unowned_costs'])} 件")
        if fixed.get("idle_costs"):
            reasons.append(f"遊休リソース {len(fixed['idle_costs'])} 件")
        cost_issues.append(
            {
                "severity": "attention",
                "problem": f"固定費衛生で要確認項目があります（{' / '.join(reasons)}）。",
                "impact": "使っていない固定費や管理外コストがキャッシュランウェイを縮めます。",
                "next_action": "遊休契約の停止と全固定費へのオーナー割り当てを行ってください。",
                "evidence": f"run_rate={fixed.get('monthly_run_rate')}",
            }
        )
    unmeasured_cost = [g for g in gates if g.get("status") == "unmeasured" and g.get("metric") in ("runway_months", "ltv_cac", "gtm_pipeline")]
    gtm_is_null = ("gtm_pipeline" in res) and (gtm.get("total") is None)
    if gtm_is_null or unmeasured_cost:
        missing_names = [str(g.get("label") or g.get("metric")) for g in unmeasured_cost]
        if gtm_is_null and not any("GTM" in n for n in missing_names):
            missing_names.append("GTM パイプライン実績")
        cost_issues.append(
            {
                "severity": "attention",
                "problem": f"財務・成長判断に必要な指標（{'・'.join(missing_names)}）が未計測（null）のままです。",
                "impact": "獲得投資や人員・インフラ増強の ROI を裏付けなしで判断せざるを得ない状態です。",
                "next_action": "仮値で埋めず、実績データ（会計・CRM・課金）を接続してから投資判断を承認してください。",
                "evidence": f"null_metrics={len(missing_names)}",
            }
        )
    if gm_gate and gm_gate.get("status") == "pass" and fixed.get("status") == "GREEN":
        cost_summary_prefix = f"粗利率（{gm_gate.get('actual')}）と固定費衛生（{fixed.get('monthly_run_rate')}/月）は健全です。"
    else:
        cost_summary_prefix = ""
    cost_status = _axis_status(cost_issues)
    cost_headline = (
        (f"{cost_summary_prefix}ただし{cost_issues[0]['problem']}" if (cost_summary_prefix and cost_issues) else cost_issues[0]["problem"])
        if cost_issues
        else (cost_summary_prefix or "粗利・固定費・主要財務指標に異常は検出されていません。")
    )

    # --- 3. システム・信頼性・ガバナンス (System) ---
    sys_issues: list[dict[str, str]] = []
    if dlq_cards or float(l2l_health.get("outbox_dead_rate", 0) or 0) > 0.05:
        dead_rate = l2l_health.get("outbox_dead_rate", 0)
        err_classes = sorted({str(c.get("error_class", "unknown")) for c in dlq_cards})
        sys_issues.append(
            {
                "severity": "blocked",
                "problem": f"非同期配信でリトライ上限超過の DLQ が発生しています（失敗率 {dead_rate} / 原因: {', '.join(err_classes) or '不明'}）。",
                "impact": "注文・通知・学習イベントが後続工場に届かず、業務フローと計測が途中で切れます。",
                "next_action": "接続先障害の原因解消とリトライ予算の見直しを行い、安全確認後に再送してください。",
                "evidence": f"dlq={len(dlq_cards)}, rate={dead_rate}",
            }
        )
    if l2l_transition.get("action") == "demote":
        sys_issues.append(
            {
                "severity": "attention",
                "problem": f"信頼性低下により、自律レベルを {l2l_transition.get('from_level')} から {l2l_transition.get('to_level')} へ下げる提案が出ています。",
                "impact": "自動実行を続けると障害の連鎖や未検証リリースが拡大する恐れがあります。",
                "next_action": "DLQ・ハンドオフ原因を解消するまで人間確認を挟む運用へ戻すか判断してください。",
                "evidence": str(l2l_transition.get("reason", "demote")),
            }
        )
    billing_gate = next((g for g in gates if g.get("metric") == "stripe_live_enabled" and g.get("status") == "fail"), None)
    if billing_gate:
        sys_issues.append(
            {
                "severity": "blocked",
                "problem": "本番決済（Stripe 等）および本番テレメトリ連携が未開通です。",
                "impact": "売上の自動回収と実利用データの還流が動作せず、収益サイクルが閉じません。",
                "next_action": "本番キー設定・SSOT価格一致・Webhook検証・同意ゲートをまとめて疎通確認してください。",
                "evidence": "stripe_live_enabled=0",
            }
        )
    if policy_harness.get("ok") is False:
        sys_issues.append(
            {
                "severity": "blocked",
                "problem": f"Policy Harness の必須ルールで {policy_harness.get('blocked', 0)} 件のブロック違反があります。",
                "impact": "ガバナンス境界を破る変更が本番へ混入する恐れがあります。",
                "next_action": "違反した MP-* ルールを修正し、再チェックで全件 PASS を確認してください。",
                "evidence": f"blocked={policy_harness.get('blocked', 0)}",
            }
        )
    unpromoted = int(promotions.get("unpromoted_count", 0) or 0)
    if unpromoted > 0:
        sys_issues.append(
            {
                "severity": "attention",
                "problem": f"人間が下した意思決定のうち {unpromoted} 件がまだ決定論チェック（System-2 CI）に昇格されていません。",
                "impact": "同じ判断がエージェントごとにブレたり、再発防止が属人化します。",
                "next_action": "未昇格決定を Policy Harness の自動ルールへ昇格するか、例外扱いの期限を決めてください。",
                "evidence": f"unpromoted={unpromoted}",
            }
        )
    if eval_hygiene.get("warning"):
        sys_issues.append(
            {
                "severity": "attention",
                "problem": "ローカル作業ツリーが origin/main より古く、評価結果に誤検知が混ざる状態です。",
                "impact": "既に実装済みの機能を『未実装』と誤認して判断を誤る恐れがあります。",
                "next_action": "origin/main と同期した exact-head 上で再評価してください。",
                "evidence": f"behind={eval_hygiene.get('behind_origin_main')}",
            }
        )
    high_bcp = int(bcp.get("high", 0) or 0)
    if high_bcp > 0:
        sys_issues.append(
            {
                "severity": "attention",
                "problem": f"BCP・事業継続リスクの High 項目が {high_bcp} 件残っています。",
                "impact": "属人化・障害・主要ベンダー停止時に事業停止リスクがあります。",
                "next_action": "High リスクごとに代替手順・権限移譲・DR 演習の実施日を決めてください。",
                "evidence": f"bcp_high={high_bcp}",
            }
        )
    sys_status = _axis_status(sys_issues)
    sys_headline = (
        sys_issues[0]["problem"]
        if sys_issues
        else "配信信頼性・Policy Harness・自律制御に停止要因は検出されていません。"
    )

    # --- 4. 顧客ニーズ・価値接続 (Customer Need) ---
    cust_issues: list[dict[str, str]] = []
    bottleneck = l1.get("bottleneck_edge") or None
    if bottleneck and int(bottleneck.get("score", 100)) < 70:
        cust_issues.append(
            {
                "severity": "blocked" if int(bottleneck.get("score", 100)) < 50 else "attention",
                "problem": f"顧客体験の最大ボトルネックは「{bottleneck.get('edge')}」の接続（{bottleneck.get('score')}点）です。",
                "impact": "単体機能は動いていても、顧客が価値を継続利用・成果実感する手前で流れが断絶しています。",
                "next_action": "孤立した新機能追加を止め、この境界（オンボーディング・課金・計測還流）を最優先で閉じてください。",
                "evidence": f"edge={bottleneck.get('edge')} ({bottleneck.get('score')}pt)",
            }
        )
    pending_hnd = [h for h in handoffs if h.get("status") == "pending"]
    if pending_hnd:
        cust_issues.append(
            {
                "severity": "attention",
                "problem": f"モジュール間の受け渡し検証待ちが {len(pending_hnd)} 件残っています。",
                "impact": "営業・開発・提供の間で引継ぎが未完了のまま滞留し、顧客対応の遅れにつながります。",
                "next_action": "証跡付きでハンドオフを完了（verify）させ、滞留箇所のチェックリストを自動化してください。",
                "evidence": f"pending_handoffs={len(pending_hnd)}",
            }
        )
    proposed_exps = [e for e in experiments if e.get("status") == "pr_proposed"]
    if proposed_exps:
        pat = str(proposed_exps[0].get("pattern", "unspecified"))
        cnt = proposed_exps[0].get("count", 0)
        cust_issues.append(
            {
                "severity": "attention",
                "problem": f"繰り返し発生した失注・不満パターン（{pat} / {cnt}件）の改善実験が PR 承認待ちで止まっています。",
                "impact": "顧客の離脱・失注理由が分かっているのに、改善が現場へ反映されていません。",
                "next_action": "実験 PR をレビュー・マージし、効果計測（21日）を開始してください。",
                "evidence": f"pr_proposed={len(proposed_exps)}",
            }
        )
    if int(steering.get("pending_count", 0) or 0) > 0:
        cust_issues.append(
            {
                "severity": "attention",
                "problem": f"UX・実験テーマのうち {steering.get('pending_count')} 件が検証待ちで止まっています。",
                "impact": "顧客視点の改善仮説が検証完了まで閉じきれていません。",
                "next_action": "滞留トピックを finish または hold（理由明記）で終端状態にしてください。",
                "evidence": f"stall_rate={steering.get('stall_rate')}",
            }
        )
    cust_status = _axis_status(cust_issues)
    cust_headline = (
        cust_issues[0]["problem"]
        if cust_issues
        else "顧客フローの主要接続・実験検証は健全に循環しています。"
    )

    axes = [
        {"axis": "legal", "label": "法務・契約・同意", "status": legal_status, "status_label": _status_label(legal_status), "headline": legal_headline, "issues": legal_issues},
        {"axis": "cost", "label": "コスト・収益・財務", "status": cost_status, "status_label": _status_label(cost_status), "headline": cost_headline, "issues": cost_issues},
        {"axis": "system", "label": "システム・信頼性", "status": sys_status, "status_label": _status_label(sys_status), "headline": sys_headline, "issues": sys_issues},
        {"axis": "customer", "label": "顧客ニーズ・接続", "status": cust_status, "status_label": _status_label(cust_status), "headline": cust_headline, "issues": cust_issues},
    ]

    blocked_axes = [a["label"] for a in axes if a["status"] == "blocked"]
    if blocked_axes:
        exec_summary = (
            f"いま優先して解消すべき停止要因は「{'・'.join(blocked_axes)}」です。"
            f"人間承認待ちは {len(pending_approvals)} 件あります。"
            "新機能追加よりも、同意・課金・配信の断絶を先に閉じてください。"
        )
    elif any(a["status"] == "attention" for a in axes):
        exec_summary = (
            "致命的な停止はありませんが、未計測指標・未昇格ルール・検証待ち項目の解消が残っています。"
        )
    else:
        exec_summary = "法務・コスト・システム・顧客ニーズの 4 軸すべてに停止要因は検出されていません。"

    return {
        "schema_version": "cstack.cognitive-diagnosis/v1",
        "executive_summary": exec_summary,
        "blocked_axis_count": len(blocked_axes),
        "pending_approval_count": len(pending_approvals),
        "axes": axes,
        "tabs": _build_tab_narratives(
            pending_approvals=pending_approvals,
            outbox=list(snapshot.get("outbox") or []),
            handoffs=handoffs,
            dlq_cards=dlq_cards,
            l2l_transition=l2l_transition,
            l2l_health=l2l_health,
            experiments=experiments,
            imp_cards=imp_cards,
            workbench=dict(snapshot.get("workbench") or {}),
            backbone=backbone,
            ledger=dict(snapshot.get("ledger") or {}),
            governance_runtime=dict(snapshot.get("governance_runtime") or {}),
        ),
    }


_ACTION_JA: dict[str, tuple[str, str]] = {
    "close": ("契約締結の確定", "承認すると請求・提供フローへ進みます。法務・同意・金額条件を確認してください。"),
    "price": ("価格・条件の変更", "粗利率と既存顧客の契約整合に影響します。SSOT 価格表との一致を確認してください。"),
    "strategy": ("経営方針・本番切替", "不可逆な事業判断です。法務・コスト・障害復旧手順の準備を確認してください。"),
    "legal": ("法務・規約判断", "個人情報・契約責任に直結します。弁護士確認済みの証跡を紐付けてください。"),
    "l3_promote": ("自律レベル L3 昇格", "人間確認を省く強ゲートへ移行します。直近の失敗率・DLQ が基準内であることを確認してください。"),
    "review_merge": ("変更のコード・品質レビュー", "リスク高め、または未検証軸が残る変更です。影響範囲と回帰テストを確認してください。"),
    "outreach": ("顧客への初回連絡", "24時間以内に差戻しがない場合、自動で送信キューへ進みます。"),
    "pitch": ("提案送付", "SSOT 価格と必須同意条件を満たした提案書のみ送信されます。"),
    "spec": ("開発仕様の確定", "着工前にコスト・工数上限と依存関係を確認する段階です。"),
}

_HANDOFF_JA: dict[str, str] = {
    "missing_required_consent_tags": "必須同意タグ（データ処理同意・プライバシー通知等）が欠落しているため、法務リスク防止のため停止中。",
    "benchmark_failed": "品質ベンチマーク基準を下回ったため、リリース境界で停止中。",
    "verified": "証跡確認済みで次工程へ正しく受け渡し完了。",
}

_CATEGORY_JA: dict[str, tuple[str, str]] = {
    "consent_block": ("法務・同意ブロック", "必須同意を成約申請前に回収するチェックへ前倒ししてください。"),
    "dlq": ("配信リトライ超過 (DLQ)", "宛先の障害原因を解消し、適応リトライ予算を確認してから再送してください。"),
    "handoff_gap": ("工程間の受け渡し詰まり", "上流の必須入力と契約スキーマを揃え、証跡漏れを自動検知してください。"),
    "experiment_decision": ("実験の採用/差戻し判定", "計測結果に基づき、改善 PR の採用または差戻しを人間レビューで確定してください。"),
}


def _build_tab_narratives(
    *,
    pending_approvals: list[dict[str, Any]],
    outbox: list[dict[str, Any]],
    handoffs: list[dict[str, Any]],
    dlq_cards: list[dict[str, Any]],
    l2l_transition: Mapping[str, Any],
    l2l_health: Mapping[str, Any],
    experiments: list[dict[str, Any]],
    imp_cards: list[dict[str, Any]],
    workbench: Optional[Mapping[str, Any]] = None,
    backbone: Optional[Mapping[str, Any]] = None,
    ledger: Optional[Mapping[str, Any]] = None,
    governance_runtime: Optional[Mapping[str, Any]] = None,
) -> dict[str, Any]:
    tier1_ready = [o for o in outbox if o.get("tier") == 1 and o.get("status") == "ready"]
    blocked_hnd = [h for h in handoffs if h.get("status") == "blocked"]
    pending_hnd = [h for h in handoffs if h.get("status") == "pending"]

    approvals_summary = (
        f"現在、人間判断が必要な Tier 2 承認が {len(pending_approvals)} 件、24時間差戻し可能な Tier 1 が {len(tier1_ready)} 件あります。"
        "承認は必ず申請者とは別の担当者（SoD）が実施してください。"
        if (pending_approvals or tier1_ready)
        else "現在、承認待ち・差戻し待機の案件はありません。"
    )
    approval_guides = {}
    for a in pending_approvals:
        act = str(a.get("action", ""))
        label, note = _ACTION_JA.get(act, ("高影響アクション", "影響範囲と根拠証跡を確認してから承認・却下を判断してください。"))
        approval_guides[str(a.get("id", ""))] = {"label": label, "note": note}

    tier1_guides = {}
    for o in tier1_ready:
        act = str(o.get("action", ""))
        label, note = _ACTION_JA.get(act, ("自動送信予定アクション", "問題がある場合は期限内に「差戻し」で停止できます。"))
        tier1_guides[str(o.get("id", ""))] = {"label": label, "note": note}

    factories_summary = (
        f"工程間の受け渡しで停止中が {len(blocked_hnd)} 件、確認待ちが {len(pending_hnd)} 件、配信失敗 (DLQ) が {len(dlq_cards)} 件あります。"
        "まず停止中 (BLOCKED) の同意・品質ゲートと DLQ から解消すると、全体の流れが再開します。"
        if (blocked_hnd or dlq_cards or pending_hnd)
        else "営業〜開発〜提供〜仕訳の受け渡しはすべて正常に完了しています。"
    )
    handoff_notes = {}
    for h in handoffs:
        reason = str(h.get("reason") or "")
        st = str(h.get("status", ""))
        handoff_notes[str(h.get("handoff_id", ""))] = _HANDOFF_JA.get(
            reason,
            "証跡付きで受け渡しを完了 (verify) させてください。" if st == "pending" else "受け渡し完了済み。",
        )

    tr_action = str(l2l_transition.get("action", "hold"))
    if tr_action == "demote":
        tr_text = (
            f"失敗率（DLQ率 {l2l_health.get('outbox_dead_rate', 0)}）が安全基準を超えたため、"
            f"自律レベルを {l2l_transition.get('from_level')} → {l2l_transition.get('to_level')} へ下げる提案を出しています（自動変更はしません）。"
        )
    elif tr_action == "promote":
        tr_text = (
            f"安定ウィンドウを満たしたため、{l2l_transition.get('from_level')} → {l2l_transition.get('to_level')} への昇格候補が出ています。"
        )
    else:
        tr_text = "現在は追加の安定運用データを蓄積中です。自律レベルは維持しています。"

    learning_summary = (
        f"{tr_text} 改善実験の提案は {len(experiments)} 件、中間改善カードは {len(imp_cards)} 件あります。"
    )
    card_guides = {}
    for c in imp_cards:
        cat = str(c.get("category", ""))
        label, action = _CATEGORY_JA.get(cat, ("中間改善項目", "原因箇所の契約・運用手順を見直してください。"))
        card_guides[str(c.get("card_id", ""))] = {"label": label, "action": action}

    wb = dict(workbench) if isinstance(workbench, Mapping) else {}
    bb = dict(backbone) if isinstance(backbone, Mapping) else {}
    ld = dict(ledger) if isinstance(ledger, Mapping) else {}
    gr = dict(governance_runtime) if isinstance(governance_runtime, Mapping) else {}

    sessions = list(wb.get("sessions") or [])
    available_backends = sum(1 for b in (wb.get("backends") or []) if b.get("available"))
    if wb.get("stopped"):
        workbench_summary = (
            "自律ループは現在緊急停止（STOP ラッチ作動中）です。"
            "原因確認と差分レビューが完了するまで、新規のエージェント実行はすべて拒否されます。"
        )
    else:
        workbench_summary = (
            f"利用可能なエージェントは {available_backends} 種、セッション履歴は {len(sessions)} 件です。"
            "変更はトークン剥離済みの隔離 Worktree で実行し、必ず作成者とは別の検証者（author != verifier）が独立検証します。"
        )

    ph = dict(bb.get("policy_harness") or {})
    promo = dict(bb.get("promotions") or {})
    a3 = dict(gr.get("artifacts_3state") or {})
    ret = dict(gr.get("retention_policy") or {})
    lag = dict(gr.get("legal_avoidance_gate") or {})
    ledger_ok = ld.get("ok") is not False
    drift_cnt = int(a3.get("drift_count", 0) or 0)
    ledger_parts: list[str] = [
        "意思決定・監査台帳のハッシュチェーンは正常です。" if ledger_ok else "警告: 監査台帳のハッシュチェーンに不整合があります。",
    ]
    if ph:
        blocked_n = int(ph.get("blocked", 0) or 0)
        ph_state = "全件適合" if ph.get("ok", True) else f"ブロック違反 {blocked_n} 件"
        ledger_parts.append(
            f"Policy Harness（全{gr.get('mp_rule_count', ph.get('rule_count', 9))}ルール）は{ph_state}、"
            f"未昇格の人間決定は {promo.get('unpromoted_count', 0)} 件です。"
        )
    if lag and lag.get("ok") is False:
        ledger_parts.append("MP-09 法的リスク回避レポートに未追従またはチェーン異常があります。")
    if drift_cnt > 0:
        ledger_parts.append(f"3状態評価で origin/main 先行・ローカル欠落が {drift_cnt} 件見つかりました。")
    if ret:
        mode_ja = "開発90日保持キャップ" if ret.get("auto_expiry_enabled") else "本番無期限計測"
        ledger_parts.append(f"データ保持モードは「{mode_ja}」です。")

    return {
        "approvals": {"summary": approvals_summary, "tier2_guides": approval_guides, "tier1_guides": tier1_guides},
        "factories": {"summary": factories_summary, "handoff_notes": handoff_notes},
        "learning": {"summary": learning_summary, "transition_text": tr_text, "card_guides": card_guides},
        "workbench": {"summary": workbench_summary},
        "ledger": {"summary": " ".join(ledger_parts)},
    }
