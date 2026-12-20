"use strict";

(() => {
  const state = {
    proofToken: null,
    snapshot: null,
    activeTab: "overview",
    activeLogSession: null,
    logLines: [],
    activeReviewSession: null,
    reviewComments: [],
    reviewTasks: [],
    selectedApprovals: new Set(),
    showShortcuts: false,
  };

  function el(tag, attrs, children) {
    const node = document.createElement(tag);
    if (attrs) {
      for (const [k, v] of Object.entries(attrs)) {
        if (k === "class") node.className = v;
        else if (k === "text") node.textContent = v;
        else if (k.startsWith("on") && typeof v === "function") node.addEventListener(k.slice(2), v);
        else node.setAttribute(k, String(v));
      }
    }
    if (children) {
      for (const ch of children) {
        if (ch == null) continue;
        node.appendChild(typeof ch === "string" ? document.createTextNode(ch) : ch);
      }
    }
    return node;
  }

  function svgEl(tag, attrs) {
    const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
    if (attrs) {
      for (const [k, v] of Object.entries(attrs)) {
        node.setAttribute(k, String(v));
      }
    }
    return node;
  }

  function clear(node) {
    while (node.firstChild) node.removeChild(node.firstChild);
  }

  function setStatus(msg) {
    document.getElementById("status-message").textContent = msg;
  }

  function dotClass(status) {
    if (status === "healthy" || status === "pass" || status === "ready" || status === "ok") return "dot dot-ok";
    if (status === "gap" || status === "fail" || status === "attention" || status === "locked" || status === "dead") return "dot dot-err";
    return "dot dot-warn";
  }

  function tagClass(tag) {
    if (tag === "BLOCKED" || tag === "DLQ" || tag === "INVALID") return "tag tag-err";
    if (tag === "GAP" || tag === "UNMEASURED") return "tag tag-warn";
    if (tag === "PASS") return "tag tag-ok";
    return "tag";
  }

  async function api(path, options) {
    const headers = Object.assign({ "Content-Type": "application/json" }, (options && options.headers) || {});
    if (state.proofToken) headers["X-Cstack-Session"] = state.proofToken;
    const res = await fetch(path, Object.assign({}, options, { headers, credentials: "same-origin" }));
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    return data;
  }

  async function pairWithCode(code) {
    const data = await api("/api/pair", { method: "POST", body: JSON.stringify({ code }) });
    state.proofToken = data.session_proof;
    document.getElementById("pair-screen").classList.add("hidden");
    document.getElementById("app").classList.remove("hidden");
    await refresh();
  }

  async function refresh() {
    try {
      const snap = await api("/api/snapshot", { method: "GET" });
      state.snapshot = snap;
      renderAll();
      setStatus(`更新完了 (${new Date().toLocaleTimeString("ja-JP")})`);
    } catch (err) {
      setStatus(`エラー: ${err.message}`);
    }
  }

  function renderTopbar(snap) {
    document.getElementById("company-label").textContent = snap.policy.company_name || snap.policy.company_id;
    document.getElementById("policy-version").textContent = `policy:${snap.policy.version}`;
    document.getElementById("version-label").textContent = `cstack v${snap.version}`;
    const badge = document.getElementById("mode-badge");
    badge.classList.toggle("hidden", !snap.demo_mode);
    document.getElementById("overall-dot").className = dotClass(snap.flywheel.overall);
    document.getElementById("overall-label").textContent = snap.flywheel.overall.toUpperCase();
    const pending = snap.approvals.filter((a) => a.status === "pending").length;
    document.getElementById("tab-approvals-count").textContent = String(pending);
  }

  function renderFlywheelSvg(stages) {
    const svg = svgEl("svg", { class: "flywheel-svg", viewBox: "0 0 920 112" });
    if (!stages.length) return svg;
    const step = 900 / stages.length;
    stages.forEach((st, idx) => {
      const x = 10 + idx * step;
      const w = step - 28;
      const stroke = st.status === "gap" ? "#b91c1c" : st.status === "healthy" ? "#15803d" : "#a3a3a3";
      svg.appendChild(svgEl("rect", { x, y: 20, width: w, height: 64, fill: "#fafafa", stroke, "stroke-width": 1.2 }));
      const label = svgEl("text", { x: x + 12, y: 46, fill: "#0a0a0a", "font-size": 13, "font-weight": 600 });
      label.textContent = st.label;
      svg.appendChild(label);
      const sub = svgEl("text", { x: x + 12, y: 68, fill: "#525252", "font-size": 11, "font-family": "ui-monospace, monospace" });
      sub.textContent = `${st.passed}/${st.gate_count} ${st.status.toUpperCase()}`;
      svg.appendChild(sub);
      if (idx < stages.length - 1) {
        const ax1 = x + w;
        const ax2 = ax1 + 28;
        svg.appendChild(svgEl("line", { x1: ax1, y1: 52, x2: ax2 - 4, y2: 52, stroke: "#737373", "stroke-width": 1.2 }));
        svg.appendChild(svgEl("polygon", { points: `${ax2},52 ${ax2 - 6},48 ${ax2 - 6},56`, fill: "#737373" }));
      }
    });
    return svg;
  }

  function renderOverview(snap) {
    const root = document.getElementById("tab-overview");
    clear(root);

    const s = snap.flywheel.summary;
    const gl = snap.goal_loop || null;
    const l1 = gl && gl.flywheel_l1 ? gl.flywheel_l1 : null;
    const diag = snap.diagnosis || null;

    if (diag) {
      root.appendChild(
        el("div", { class: diag.blocked_axis_count > 0 ? "exec-banner exec-banner-blocked" : "exec-banner" }, [
          el("div", { class: "exec-banner-title", text: "経営診断サマリー（いま何が問題で、何を優先すべきか）" }),
          el("div", { class: "exec-banner-text", text: diag.executive_summary }),
        ])
      );
      root.appendChild(
        el(
          "div",
          { class: "diagnosis-grid" },
          diag.axes.map((ax) => {
            const cardCls =
              ax.status === "blocked" ? "diag-card diag-card-blocked" : ax.status === "attention" ? "diag-card diag-card-attention" : "diag-card";
            const badgeCls =
              ax.status === "blocked" ? "tag tag-err" : ax.status === "attention" ? "tag tag-warn" : "tag tag-ok";
            const body = [
              el("div", { class: "card-header-row" }, [
                el("div", { class: "section-title", text: ax.label }),
                el("span", { class: badgeCls, text: ax.status_label }),
              ]),
              el("div", { class: "diag-headline", text: ax.headline }),
            ];
            for (const iss of ax.issues.slice(0, 2)) {
              body.push(
                el("div", { class: "diag-issue" }, [
                  el("div", { class: "diag-row" }, [el("span", { class: "diag-key", text: "影響:" }), el("span", { text: iss.impact })]),
                  el("div", { class: "diag-row" }, [el("span", { class: "diag-key", text: "次手:" }), el("span", { text: iss.next_action })]),
                  el("div", { class: "diag-evidence mono muted", text: `根拠: ${iss.evidence}` }),
                ])
              );
            }
            return el("div", { class: cardCls }, body);
          })
        )
      );
    }

    const kpiRow = el("div", { class: "grid-4 section-block" }, [
      el("div", { class: "card" }, [
        el("div", { class: "section-title", text: "L1 40/60 スコア" }),
        el("div", { class: "kpi-val", text: l1 && l1.composite_score !== null ? `${l1.composite_score}/100` : "未計測" }),
        el("div", { class: "mono muted", text: l1 ? `Stage:${l1.stage_avg ?? "—"} Edge:${l1.edge_avg ?? "—"}` : "—" }),
      ]),
      el("div", { class: "card" }, [
        el("div", { class: "section-title", text: "最大ボトルネック Edge" }),
        el("div", { class: "kpi-val", text: l1 && l1.bottleneck_edge ? `${l1.bottleneck_edge.score}` : "—" }),
        el("div", { class: "mono muted", text: l1 && l1.bottleneck_edge ? l1.bottleneck_edge.edge : "未計測" }),
      ]),
      el("div", { class: "card" }, [
        el("div", { class: "section-title", text: "ゲート通過 / 未達 / null" }),
        el("div", { class: "kpi-val", text: `${s.pass} / ${s.fail} / ${s.unmeasured}` }),
        el("div", { class: "mono muted", text: `全${s.gate_count}ゲート` }),
      ]),
      el("div", { class: "card" }, [
        el("div", { class: "section-title", text: "L0 統合済Factory" }),
        el("div", { class: "kpi-val", text: gl ? `${Object.values(gl.factories).filter((v) => v === "integrated").length}/${Object.keys(gl.factories).length}` : "—" }),
        el("div", { class: "mono muted", text: gl && gl.unintegrated_factories.length ? `未統合: ${gl.unintegrated_factories.join(", ")}` : "全統合" }),
      ]),
    ]);

    if (gl && gl.eval_hygiene && gl.eval_hygiene.warning) {
      root.appendChild(
        el("div", { class: "banner-warn" }, [
          el("span", { class: "tag tag-warn", text: "DRIFT" }),
          el("span", { text: gl.eval_hygiene.warning }),
        ])
      );
    }

    const pickups = snap.flywheel.pickups;
    const pickupCards = pickups.length
      ? pickups.map((p) =>
          el("div", { class: "card" }, [
            el("div", { class: "status-inline" }, [
              el("span", { class: "mono muted", text: `#${p.rank}` }),
              el("span", { class: tagClass(p.tag), text: p.tag }),
              el("span", { class: "mono muted", text: p.stage }),
            ]),
            el("div", { class: "pickup-title", text: p.label }),
            el("div", { class: "mono muted", text: `実績: ${p.actual === null ? "未計測" : p.actual} / 目標: ${p.target}` }),
            el("div", { class: "pickup-action", text: p.action }),
          ])
        )
      : [el("div", { class: "card card-muted", text: "対応が必要な優先項目はありません。" })];

    const fwCard = el("div", { class: "card section-block" }, [
      el("div", { class: "section-title", text: "フライホイール構造" }),
      renderFlywheelSvg(snap.flywheel.stages),
    ]);

    const gateRows = snap.flywheel.gates.map((g) =>
      el("tr", {}, [
        el("td", { class: "mono", text: g.id }),
        el("td", { text: g.label }),
        el("td", { class: "mono", text: g.stage }),
        el("td", { class: "mono", text: g.actual === null ? "未計測" : g.actual }),
        el("td", { class: "mono", text: `${g.op} ${g.target}` }),
        el("td", {}, [el("span", { class: tagClass(g.tag), text: g.tag })]),
      ])
    );

    root.appendChild(kpiRow);
    if (gl && gl.factories) {
      root.appendChild(
        el("div", { class: "card section-block" }, [
          el("div", { class: "section-title", text: "L0 Factory 接続マトリクス (F1–F7)" }),
          el(
            "div",
            { class: "factory-matrix" },
            Object.entries(gl.factories).map(([fname, fstatus]) =>
              el("span", { class: fstatus === "integrated" ? "tag tag-ok" : "tag tag-warn", text: `${fname}:${fstatus.toUpperCase()}` })
            )
          ),
        ])
      );
    }
    root.appendChild(el("div", { class: "section-block" }, [el("div", { class: "section-title", text: "優先対応 Pick Ups (上位3件)" }), el("div", { class: "grid-3" }, pickupCards)]));
    root.appendChild(fwCard);
    root.appendChild(
      el("div", { class: "card" }, [
        el("div", { class: "section-title", text: "全ゲート状況 (実績 vs null)" }),
        el("table", {}, [
          el("thead", {}, [el("tr", {}, [el("th", { text: "ID" }), el("th", { text: "指標" }), el("th", { text: "ステージ" }), el("th", { text: "実績" }), el("th", { text: "目標" }), el("th", { text: "状態" })])]),
          el("tbody", {}, gateRows),
        ]),
      ])
    );
  }

  function renderApprovals(snap) {
    const root = document.getElementById("tab-approvals");
    clear(root);

    const apNar = (snap.diagnosis && snap.diagnosis.tabs && snap.diagnosis.tabs.approvals) || null;
    if (apNar) {
      root.appendChild(
        el("div", { class: "exec-banner" }, [
          el("div", { class: "exec-banner-title", text: "承認キューの判断ポイント（何を承認すると何が起きるか）" }),
          el("div", { class: "exec-banner-text", text: apNar.summary }),
        ])
      );
    }

    const apRows = snap.approvals.map((a) => {
      const guide = (apNar && apNar.tier2_guides && apNar.tier2_guides[a.id]) || null;
      const actionCell = el("td", { class: "actions-row" });
      if (a.status === "pending") {
        actionCell.appendChild(
          el("button", {
            class: "btn btn-primary",
            text: "承認",
            onclick: async () => {
              try {
                await api("/api/approvals/decide", {
                  method: "POST",
                  body: JSON.stringify({ approval_id: a.id, decision: "approved", approver: "operator", reason: "cockpit_approved" }),
                });
                await refresh();
              } catch (err) {
                setStatus(`承認失敗: ${err.message}`);
              }
            },
          })
        );
        actionCell.appendChild(
          el("button", {
            class: "btn btn-danger",
            text: "却下",
            onclick: async () => {
              try {
                await api("/api/approvals/decide", {
                  method: "POST",
                  body: JSON.stringify({ approval_id: a.id, decision: "rejected", approver: "operator", reason: "cockpit_rejected" }),
                });
                await refresh();
              } catch (err) {
                setStatus(`却下失敗: ${err.message}`);
              }
            },
          })
        );
      } else {
        actionCell.appendChild(el("span", { class: "mono muted", text: a.approver || "—" }));
      }
      const cb = a.status === "pending"
        ? el("input", {
            type: "checkbox",
            ...(state.selectedApprovals.has(a.id) ? { checked: "checked" } : {}),
            onchange: (ev) => {
              if (ev.target.checked) state.selectedApprovals.add(a.id);
              else state.selectedApprovals.delete(a.id);
            },
          })
        : el("span", { class: "muted", text: "—" });
      return el("tr", {}, [
        el("td", {}, [cb]),
        el("td", { class: "mono", text: a.id }),
        el("td", {}, [
          el("div", { class: "strong-val", text: guide ? guide.label : a.action }),
          el("div", { class: "mono muted", text: a.action }),
        ]),
        el("td", { class: "mono", text: a.entity_id }),
        el("td", { class: "mono", text: a.requester }),
        el("td", {}, [
          el("div", { text: a.reason || "—" }),
          guide ? el("div", { class: "muted sub-note", text: guide.note }) : null,
        ]),
        el("td", {}, [el("span", { class: "tag", text: a.status.toUpperCase() })]),
        actionCell,
      ]);
    });

    const tier1Rows = snap.outbox
      .filter((o) => o.tier === 1 && o.status === "ready")
      .map((o) => {
        const g1 = (apNar && apNar.tier1_guides && apNar.tier1_guides[o.id]) || null;
        return el("tr", {}, [
          el("td", { class: "mono", text: o.id }),
          el("td", {}, [
            el("div", { class: "strong-val", text: g1 ? g1.label : o.action }),
            g1 ? el("div", { class: "muted sub-note", text: g1.note }) : null,
          ]),
          el("td", { class: "mono", text: o.receiver }),
          el("td", { class: "mono", text: o.override_until || "—" }),
          el("td", {}, [
            el("button", {
              class: "btn btn-danger",
              text: "差戻し",
              onclick: async () => {
                try {
                  await api("/api/outbox/override", { method: "POST", body: JSON.stringify({ outbox_id: o.id, reason: "cockpit_override" }) });
                  await refresh();
                } catch (err) {
                  setStatus(`差戻し失敗: ${err.message}`);
                }
              },
            }),
          ]),
        ]);
      });

    root.appendChild(
      el("div", { class: "card section-block" }, [
        el("div", { class: "card-header-row" }, [
          el("div", { class: "section-title title-tight", text: "Tier 2 人間承認キュー (SoD / スコープハッシュ検証)" }),
          el("div", { class: "actions-row" }, [
            el("button", {
              class: "btn btn-primary",
              text: "選択を一括承認",
              onclick: async () => {
                const ids = Array.from(state.selectedApprovals);
                if (!ids.length) {
                  setStatus("一括承認する項目を選択してください");
                  return;
                }
                try {
                  const res = await api("/api/approvals/batch_decide", {
                    method: "POST",
                    body: JSON.stringify({ approval_ids: ids, decision: "approved", approver: "operator", reason: "cockpit_batch_approved" }),
                  });
                  state.selectedApprovals.clear();
                  setStatus(`一括承認完了: ${res.succeeded}/${res.total}`);
                  await refresh();
                } catch (err) {
                  setStatus(`一括承認一部失敗: ${err.message}`);
                  await refresh();
                }
              },
            }),
            el("button", {
              class: "btn btn-danger",
              text: "選択を一括却下",
              onclick: async () => {
                const ids = Array.from(state.selectedApprovals);
                if (!ids.length) {
                  setStatus("一括却下する項目を選択してください");
                  return;
                }
                try {
                  const res = await api("/api/approvals/batch_decide", {
                    method: "POST",
                    body: JSON.stringify({ approval_ids: ids, decision: "rejected", approver: "operator", reason: "cockpit_batch_rejected" }),
                  });
                  state.selectedApprovals.clear();
                  setStatus(`一括却下完了: ${res.succeeded}/${res.total}`);
                  await refresh();
                } catch (err) {
                  setStatus(`一括却下一部失敗: ${err.message}`);
                  await refresh();
                }
              },
            }),
          ]),
        ]),
        el("table", {}, [
          el("thead", {}, [el("tr", {}, [el("th", { text: "選択" }), el("th", { text: "ID" }), el("th", { text: "操作" }), el("th", { text: "対象" }), el("th", { text: "申請者" }), el("th", { text: "理由" }), el("th", { text: "状態" }), el("th", { text: "操作" })])]),
          el("tbody", {}, apRows.length ? apRows : [el("tr", {}, [el("td", { colspan: 8, class: "muted", text: "承認案件はありません。" })])]),
        ]),
      ])
    );

    root.appendChild(
      el("div", { class: "card" }, [
        el("div", { class: "section-title", text: "Tier 1 実行待機 (24時間差戻しウィンドウ)" }),
        el("table", {}, [
          el("thead", {}, [el("tr", {}, [el("th", { text: "ID" }), el("th", { text: "操作" }), el("th", { text: "宛先" }), el("th", { text: "差戻し期限" }), el("th", { text: "操作" })])]),
          el("tbody", {}, tier1Rows.length ? tier1Rows : [el("tr", {}, [el("td", { colspan: 5, class: "muted", text: "待機中の Tier 1 アクションはありません。" })])]),
        ]),
      ])
    );
  }

  function renderFactories(snap) {
    const root = document.getElementById("tab-factories");
    clear(root);

    const fNar = (snap.diagnosis && snap.diagnosis.tabs && snap.diagnosis.tabs.factories) || null;
    if (fNar) {
      root.appendChild(
        el("div", { class: "exec-banner" }, [
          el("div", { class: "exec-banner-title", text: "ファクトリー稼働診断（どこで受け渡しが止まっているか）" }),
          el("div", { class: "exec-banner-text", text: fNar.summary }),
        ])
      );
    }

    const demandLane = el("div", { class: "card" }, [
      el("div", { class: "section-title", text: "需要ファクトリー (Demand S1–S5)" }),
      el("div", { class: "actions-row wrap-row" }, snap.factories.demand_stages.map((s) => el("span", { class: "tag", text: s }))),
    ]);
    const deliveryLane = el("div", { class: "card" }, [
      el("div", { class: "section-title", text: "提供ファクトリー (Delivery D1–D5)" }),
      el("div", { class: "actions-row wrap-row" }, snap.factories.delivery_stages.map((s) => el("span", { class: "tag", text: s }))),
    ]);

    const dlqRows = snap.factories.dlq_cards.map((c) =>
      el("tr", {}, [
        el("td", { class: "mono", text: c.card_id }),
        el("td", { class: "mono", text: c.outbox_id }),
        el("td", { class: "mono", text: `${c.action} -> ${c.receiver}` }),
        el("td", { class: "mono", text: String(c.attempts) }),
        el("td", { class: "mono", text: c.error_class }),
        el("td", {}, [el("span", { class: "tag tag-err", text: c.tag })]),
      ])
    );

    const obxRows = snap.outbox.slice(0, 15).map((o) =>
      el("tr", {}, [
        el("td", { class: "mono", text: o.id }),
        el("td", { class: "mono", text: `T${o.tier}` }),
        el("td", { class: "mono", text: o.action }),
        el("td", { class: "mono", text: o.receiver }),
        el("td", { class: "status-inline" }, [el("span", { class: dotClass(o.status) }), el("span", { class: "mono", text: o.status })]),
        el("td", { class: "mono", text: `${o.attempts}/${o.max_attempts}` }),
      ])
    );

    const hndRows = (snap.factories.handoffs || []).slice(0, 15).map((h) => {
      const note = (fNar && fNar.handoff_notes && fNar.handoff_notes[h.handoff_id]) || h.reason || "—";
      return el("tr", {}, [
        el("td", { class: "mono", text: h.handoff_id }),
        el("td", { class: "mono", text: `${h.from_module} -> ${h.to_module}` }),
        el("td", { class: "mono", text: h.contract_schema }),
        el("td", {}, [el("span", { class: h.status === "blocked" ? "tag tag-err" : h.status === "verified" ? "tag tag-ok" : "tag tag-warn", text: h.status.toUpperCase() })]),
        el("td", { text: note }),
      ]);
    });

    const jrnRows = (snap.factories.journal || []).slice(0, 12).map((j) =>
      el("tr", {}, [
        el("td", { class: "mono", text: j.entry_ref }),
        el("td", { class: "mono", text: j.entity_id }),
        el("td", { class: "mono", text: j.account_type }),
        el("td", { class: "mono", text: `${j.amount_decimal} ${j.currency}` }),
        el("td", { class: "mono muted", text: j.evidence_ref }),
      ])
    );

    root.appendChild(el("div", { class: "grid-2 section-block" }, [demandLane, deliveryLane]));
    root.appendChild(
      el("div", { class: "card section-block" }, [
        el("div", { class: "section-title", text: "モジュール間ハンドオフ契約 (Handoffs)" }),
        el("table", {}, [
          el("thead", {}, [el("tr", {}, [el("th", { text: "ID" }), el("th", { text: "経路" }), el("th", { text: "契約スキーマ" }), el("th", { text: "状態" }), el("th", { text: "理由" })])]),
          el("tbody", {}, hndRows.length ? hndRows : [el("tr", {}, [el("td", { colspan: 5, class: "muted", text: "ハンドオフ記録はありません。" })])]),
        ]),
      ])
    );
    root.appendChild(
      el("div", { class: "card section-block" }, [
        el("div", { class: "section-title", text: "不変仕訳ジャーナル (SQLite トリガ保護)" }),
        el("table", {}, [
          el("thead", {}, [el("tr", {}, [el("th", { text: "Ref" }), el("th", { text: "対象" }), el("th", { text: "科目" }), el("th", { text: "金額 (Decimal)" }), el("th", { text: "証跡" })])]),
          el("tbody", {}, jrnRows.length ? jrnRows : [el("tr", {}, [el("td", { colspan: 5, class: "muted", text: "仕訳記録はありません。" })])]),
        ]),
      ])
    );
    root.appendChild(
      el("div", { class: "card section-block" }, [
        el("div", { class: "section-title", text: "DLQ エスカレーションカード (生ペイロード非公開)" }),
        el("table", {}, [
          el("thead", {}, [el("tr", {}, [el("th", { text: "カード" }), el("th", { text: "Outbox" }), el("th", { text: "経路" }), el("th", { text: "試行" }), el("th", { text: "エラー種別" }), el("th", { text: "状態" })])]),
          el("tbody", {}, dlqRows.length ? dlqRows : [el("tr", {}, [el("td", { colspan: 6, class: "muted", text: "DLQ 項目はありません。" })])]),
        ]),
      ])
    );
    root.appendChild(
      el("div", { class: "card" }, [
        el("div", { class: "card-header-row" }, [
          el("div", { class: "section-title", text: "トランザクショナル Outbox" }),
          el("button", {
            class: "btn",
            text: "オフライン排出",
            onclick: async () => {
              await api("/api/outbox/drain", { method: "POST", body: JSON.stringify({}) });
              await refresh();
            },
          }),
        ]),
        el("table", {}, [
          el("thead", {}, [el("tr", {}, [el("th", { text: "ID" }), el("th", { text: "Tier" }), el("th", { text: "操作" }), el("th", { text: "宛先" }), el("th", { text: "状態" }), el("th", { text: "試行" })])]),
          el("tbody", {}, obxRows),
        ]),
      ])
    );
  }

  function renderLearning(snap) {
    const root = document.getElementById("tab-learning");
    clear(root);

    const lNar = (snap.diagnosis && snap.diagnosis.tabs && snap.diagnosis.tabs.learning) || null;
    if (lNar) {
      root.appendChild(
        el("div", { class: "exec-banner" }, [
          el("div", { class: "exec-banner-title", text: "自己改善・自律レベル診断（何を根拠に改善／降格を提案しているか）" }),
          el("div", { class: "exec-banner-text", text: lNar.summary }),
        ])
      );
    }

    const levels = ["L0_OBSERVE", "L1_ADVISORY", "L2_SOFT_GATE", "L3_HARD_GATE"];
    const ladder = el("div", { class: "ladder section-block" }, levels.map((lv) =>
      el("div", { class: lv === snap.l2l.current_level ? "ladder-step active" : "ladder-step" }, [
        el("div", { class: "mono strong-val", text: lv }),
        el("div", { class: "muted sub-note", text: lv === "L3_HARD_GATE" ? "Tier 2 承認必須" : lv === snap.l2l.current_level ? "現在レベル" : "段階候補" }),
      ])
    ));

    const h = snap.l2l.health;
    const t = snap.l2l.transition;
    const imp = snap.l2l.improvements || { experiments: [], l2l_plans: [], improvement_cards: [], retry_budgets: [] };
    const expRows = imp.experiments.map((e) =>
      el("tr", {}, [
        el("td", { class: "mono", text: e.experiment_id }),
        el("td", { class: "mono", text: e.side }),
        el("td", { class: "mono", text: e.pattern }),
        el("td", { class: "mono", text: String(e.count) }),
        el("td", { class: "mono", text: e.annual_impact }),
        el("td", {}, [el("span", { class: "tag", text: e.status.toUpperCase() })]),
      ])
    );
    const cardRows = imp.improvement_cards.map((c) => {
      const cg = (lNar && lNar.card_guides && lNar.card_guides[c.card_id]) || null;
      return el("tr", {}, [
        el("td", {}, [
          el("div", { class: "strong-val", text: cg ? cg.label : c.category }),
          el("div", { class: "mono muted", text: c.card_id }),
        ]),
        el("td", { class: "mono", text: c.module_pair }),
        el("td", {}, [
          el("div", { text: c.summary }),
          cg ? el("div", { class: "muted sub-note", text: `次手: ${cg.action}` }) : null,
        ]),
        el("td", {}, [el("span", { class: c.severity === "critical" ? "tag tag-err" : "tag tag-warn", text: c.severity.toUpperCase() })]),
      ]);
    });
    const planRows = imp.l2l_plans.map((p) =>
      el("tr", {}, [
        el("td", { class: "mono", text: p.plan_id }),
        el("td", { class: "mono", text: p.target_id }),
        el("td", { class: "mono", text: p.forecast_value }),
        el("td", { class: "mono", text: p.adjusted_forecast || "—" }),
        el("td", { class: "mono", text: p.forecast_error || "—" }),
        el("td", {}, [el("span", { class: p.stress_status === "ready" ? "tag tag-ok" : "tag tag-warn", text: p.stress_status.toUpperCase() })]),
      ])
    );

    root.appendChild(el("div", { class: "section-title", text: "L2L 自律ラダー (L0–L3)" }));
    root.appendChild(ladder);
    root.appendChild(
      el("div", { class: "grid-3 section-block" }, [
        el("div", { class: "card" }, [el("div", { class: "section-title", text: "Outbox Dead Rate" }), el("div", { class: "kpi-val", text: String(h.outbox_dead_rate) })]),
        el("div", { class: "card" }, [el("div", { class: "section-title", text: "Policy Invalidation Rate" }), el("div", { class: "kpi-val", text: String(h.policy_invalidation_rate) })]),
        el("div", { class: "card" }, [el("div", { class: "section-title", text: "遷移提案 (自動適用なし)" }), el("div", { class: "mono transition-val", text: `${t.action.toUpperCase()} -> ${t.to_level}` }), el("div", { class: "muted mono sub-note", text: t.reason })]),
      ])
    );
    root.appendChild(
      el("div", { class: "card section-block" }, [
        el("div", { class: "section-title", text: "永続自己改善実験 (Outcome -> PR -> Merge検証 -> 計測 -> Adopt/Revert)" }),
        el("table", {}, [
          el("thead", {}, [el("tr", {}, [el("th", { text: "ID" }), el("th", { text: "領域" }), el("th", { text: "パターン" }), el("th", { text: "件数" }), el("th", { text: "年次影響" }), el("th", { text: "状態" })])]),
          el("tbody", {}, expRows.length ? expRows : [el("tr", {}, [el("td", { colspan: 6, class: "muted", text: "提案中の実験はありません。" })])]),
        ]),
      ])
    );
    root.appendChild(
      el("div", { class: "card section-block" }, [
        el("div", { class: "section-title", text: "中間改善カード (ハンドオフ / DLQ / 同意ブロック検知)" }),
        el("table", {}, [
          el("thead", {}, [el("tr", {}, [el("th", { text: "種別 / ID" }), el("th", { text: "境界" }), el("th", { text: "問題と次の対処" }), el("th", { text: "重要度" })])]),
          el("tbody", {}, cardRows.length ? cardRows : [el("tr", {}, [el("td", { colspan: 4, class: "muted", text: "改善カードはありません。" })])]),
        ]),
      ])
    );
    root.appendChild(
      el("div", { class: "card" }, [
        el("div", { class: "section-title", text: "L2L 予測誤差ストレステスト履歴" }),
        el("table", {}, [
          el("thead", {}, [el("tr", {}, [el("th", { text: "Plan" }), el("th", { text: "Target" }), el("th", { text: "予測" }), el("th", { text: "補正後" }), el("th", { text: "誤差" }), el("th", { text: "判定" })])]),
          el("tbody", {}, planRows.length ? planRows : [el("tr", {}, [el("td", { colspan: 6, class: "muted", text: "L2L計画はありません。" })])]),
        ]),
      ])
    );
  }

  function renderWorkbench(snap) {
    const root = document.getElementById("tab-workbench");
    clear(root);

    const wb = snap.workbench;
    const wbNar = (snap.diagnosis && snap.diagnosis.tabs && snap.diagnosis.tabs.workbench) || null;
    if (wbNar && wbNar.summary) {
      root.appendChild(
        el("div", { class: "card section-block tab-narrative" }, [
          el("div", { class: "section-title title-tight", text: "この画面の読み方（開発・隔離検証）" }),
          el("div", { class: "diagnosis-summary-text", text: wbNar.summary }),
        ])
      );
    }
    const stopCard = el("div", { class: "card section-block card-row-between" }, [
      el("div", {}, [
        el("div", { class: "section-title title-tight", text: "自律ループ STOP ラッチ" }),
        el("div", { class: "status-inline" }, [
          el("span", { class: wb.stopped ? "dot dot-err" : "dot dot-ok" }),
          el("span", { class: "mono", text: wb.stopped ? "STOPPED (停止中)" : "READY (実行可能)" }),
        ]),
      ]),
      el("button", {
        class: wb.stopped ? "btn btn-primary" : "btn btn-danger",
        text: wb.stopped ? "再開" : "緊急停止",
        onclick: async () => {
          await api("/api/autonomy/toggle", { method: "POST", body: JSON.stringify({ stop: !wb.stopped, reason: "cockpit_toggle" }) });
          await refresh();
        },
      }),
    ]);

    const backendSelect = el("select", {}, wb.backends.map((b) => el("option", { value: b.name, text: `${b.name} (${b.available ? "利用可" : "未導入"})` })));
    backendSelect.value = "mock";
    const promptInput = el("input", { type: "text", placeholder: "タスク指示を入力（デモ環境ではモック実行）" });
    const runCard = el("div", { class: "card section-block" }, [
      el("div", { class: "section-title", text: "エージェント・ディスパッチ (orca / t3code ワークベンチ)" }),
      el("form", {
        class: "wb-form",
        onsubmit: async (ev) => {
          ev.preventDefault();
          const prompt = promptInput.value.trim();
          if (!prompt) return;
          try {
            await api("/api/workbench/run", { method: "POST", body: JSON.stringify({ backend: backendSelect.value, prompt }) });
            promptInput.value = "";
            await refresh();
          } catch (err) {
            setStatus(`実行失敗: ${err.message}`);
          }
        },
      }, [backendSelect, promptInput, el("button", { type: "submit", class: "btn btn-primary", text: "実行" })]),
    ]);

    const backendRows = wb.backends.map((b) =>
      el("tr", {}, [
        el("td", { class: "mono", text: b.name }),
        el("td", { class: "mono", text: b.binary }),
        el("td", { class: "status-inline" }, [el("span", { class: b.available ? "dot dot-ok" : "dot" }), el("span", { class: "mono", text: b.available ? "利用可 (available)" : "未導入 (missing)" })]),
        el("td", { text: b.description }),
      ])
    );

    const sessionRows = wb.sessions.map((s) =>
      el("tr", {}, [
        el("td", { class: "mono", text: s.session_id }),
        el("td", { class: "mono", text: s.backend }),
        el("td", { text: s.objective }),
        el("td", { text: s.progress || "—" }),
        el("td", { text: s.next_action || "—" }),
        el("td", {}, [el("span", { class: "tag", text: s.status.toUpperCase() })]),
        el("td", { class: "actions-row" }, [
          el("button", {
            class: "btn",
            text: "ログ",
            onclick: async () => {
              try {
                const headers = state.proofToken ? { "X-Cstack-Session": state.proofToken } : {};
                const raw = await fetch(`/api/workbench/logs?session_id=${encodeURIComponent(s.session_id)}&follow=0`, {
                  headers,
                  credentials: "same-origin",
                }).then((r) => r.text());
                const parsed = [];
                for (const line of raw.split("\n")) {
                  if (line.startsWith("data:")) {
                    try {
                      const obj = JSON.parse(line.slice(5).trim());
                      if (obj.message) parsed.push(`[${obj.level || "info"}] ${obj.message}`);
                    } catch (_e) {
                      // ignore non-JSON control chunk
                    }
                  }
                }
                state.activeLogSession = s.session_id;
                state.logLines = parsed.length ? parsed : ["(ログなし)"];
                renderWorkbench(state.snapshot);
                setStatus(`ログ表示中 (${s.session_id}): ${parsed.length}行`);
              } catch (err) {
                setStatus(`ログ取得失敗: ${err.message}`);
              }
            },
          }),
          el("button", {
            class: "btn",
            text: `レビュー (${s.task_counts ? s.task_counts.done + "/" + s.task_counts.total : "0/0"})`,
            onclick: async () => {
              try {
                const [cRes, tRes] = await Promise.all([
                  api(`/api/workbench/comments?session_id=${encodeURIComponent(s.session_id)}`, { method: "GET" }),
                  api(`/api/workbench/tasks?session_id=${encodeURIComponent(s.session_id)}`, { method: "GET" }),
                ]);
                state.activeReviewSession = s.session_id;
                state.reviewComments = cRes.comments || [];
                state.reviewTasks = tRes.tasks || [];
                renderWorkbench(state.snapshot);
              } catch (err) {
                setStatus(`レビュー読込失敗: ${err.message}`);
              }
            },
          }),
          el("button", {
            class: "btn",
            text: "独立検証",
            onclick: async () => {
              try {
                await api("/api/workbench/verify", {
                  method: "POST",
                  body: JSON.stringify({ author_session: s.session_id, verifier_session: `verifier-${Date.now()}` }),
                });
                await refresh();
              } catch (err) {
                setStatus(`検証失敗: ${err.message}`);
              }
            },
          }),
        ]),
      ])
    );

    const wtInput = el("input", { type: "text", placeholder: "task-id (例: task-fix-01)" });
    const wtCard = el("div", { class: "card section-block" }, [
      el("div", { class: "section-title", text: "隔離 Worktree 操作 (トークン剥離 / 差分制限)" }),
      el("div", { class: "wb-form" }, [
        wtInput,
        el("button", {
          class: "btn btn-primary",
          text: "作成",
          onclick: async () => {
            const tid = wtInput.value.trim();
            if (!tid) return;
            try {
              await api("/api/workbench/worktree/create", { method: "POST", body: JSON.stringify({ task_id: tid }) });
              setStatus(`worktree 作成完了: ${tid}`);
              await refresh();
            } catch (err) {
              setStatus(`作成失敗: ${err.message}`);
            }
          },
        }),
        el("button", {
          class: "btn",
          text: "差分検査",
          onclick: async () => {
            const tid = wtInput.value.trim();
            if (!tid) return;
            try {
              const d = await api("/api/workbench/worktree/diff", { method: "POST", body: JSON.stringify({ task_id: tid }) });
              setStatus(`diff ${tid}: ${d.ok ? "OK" : "NG"} (${d.total_changed_lines} lines)`);
            } catch (err) {
              setStatus(`差分失敗: ${err.message}`);
            }
          },
        }),
        el("button", {
          class: "btn btn-danger",
          text: "削除",
          onclick: async () => {
            const tid = wtInput.value.trim();
            if (!tid) return;
            try {
              await api("/api/workbench/worktree/remove", { method: "POST", body: JSON.stringify({ task_id: tid }) });
              setStatus(`worktree 削除完了: ${tid}`);
              await refresh();
            } catch (err) {
              setStatus(`削除失敗: ${err.message}`);
            }
          },
        }),
      ]),
    ]);

    root.appendChild(stopCard);
    root.appendChild(wtCard);
    root.appendChild(runCard);
    root.appendChild(
      el("div", { class: "card section-block" }, [
        el("div", { class: "section-title", text: "タスクセッション & チェックポイント" }),
        el("table", {}, [
          el("thead", {}, [el("tr", {}, [el("th", { text: "Session" }), el("th", { text: "Backend" }), el("th", { text: "目的" }), el("th", { text: "進捗" }), el("th", { text: "次アクション" }), el("th", { text: "状態" }), el("th", { text: "操作" })])]),
          el("tbody", {}, sessionRows.length ? sessionRows : [el("tr", {}, [el("td", { colspan: 7, class: "muted", text: "セッションはありません。" })])]),
        ]),
      ])
    );
    if (state.activeLogSession) {
      root.appendChild(
        el("div", { class: "card section-block" }, [
          el("div", { class: "card-header-row" }, [
            el("div", { class: "section-title section-title-case", text: `SSE ログパネル: ${state.activeLogSession}` }),
            el("button", {
              class: "btn",
              text: "閉じる",
              onclick: () => {
                state.activeLogSession = null;
                state.logLines = [];
                renderWorkbench(state.snapshot);
              },
            }),
          ]),
          el("div", { class: "log-drawer", text: state.logLines.join("\n") }),
        ])
      );
    }
    if (state.activeReviewSession) {
      const cFile = el("input", { type: "text", placeholder: "file (例: src/app.py)" });
      const cLine = el("input", { type: "number", placeholder: "line", value: "1" });
      const cBody = el("input", { type: "text", placeholder: "差分レビューコメントを入力" });
      const tTitle = el("input", { type: "text", placeholder: "チェックリスト項目を追加" });
      const cRows = state.reviewComments.map((c) =>
        el("tr", {}, [
          el("td", { class: "mono", text: `${c.file_path}:${c.line_no}` }),
          el("td", { text: c.body }),
          el("td", {}, [el("span", { class: c.resolved ? "tag tag-ok" : "tag tag-warn", text: c.resolved ? "RESOLVED" : "OPEN" })]),
          el("td", {}, [
            el("button", {
              class: "btn",
              text: c.resolved ? "再開" : "解決",
              onclick: async () => {
                await api("/api/workbench/comments/resolve", {
                  method: "POST",
                  body: JSON.stringify({ comment_id: c.id, resolved: !c.resolved }),
                });
                const cRes = await api(`/api/workbench/comments?session_id=${encodeURIComponent(state.activeReviewSession)}`, { method: "GET" });
                state.reviewComments = cRes.comments || [];
                renderWorkbench(state.snapshot);
              },
            }),
          ]),
        ])
      );
      const tRows = state.reviewTasks.map((t) =>
        el("tr", {}, [
          el("td", {}, [
            el("input", {
              type: "checkbox",
              ...(t.done ? { checked: "checked" } : {}),
              onchange: async (ev) => {
                await api("/api/workbench/tasks/toggle", {
                  method: "POST",
                  body: JSON.stringify({ task_id: t.id, done: ev.target.checked }),
                });
                const tRes = await api(`/api/workbench/tasks?session_id=${encodeURIComponent(state.activeReviewSession)}`, { method: "GET" });
                state.reviewTasks = tRes.tasks || [];
                await refresh();
              },
            }),
          ]),
          el("td", { class: t.done ? "muted" : "", text: t.title }),
          el("td", {}, [el("span", { class: t.done ? "tag tag-ok" : "tag", text: t.done ? "DONE" : "TODO" })]),
        ])
      );
      root.appendChild(
        el("div", { class: "card section-block" }, [
          el("div", { class: "card-header-row" }, [
            el("div", { class: "section-title section-title-case", text: `差分レビュー & チェックリスト: ${state.activeReviewSession}` }),
            el("button", {
              class: "btn",
              text: "閉じる",
              onclick: () => {
                state.activeReviewSession = null;
                state.reviewComments = [];
                state.reviewTasks = [];
                renderWorkbench(state.snapshot);
              },
            }),
          ]),
          el("div", { class: "wb-form section-block" }, [
            cFile,
            cLine,
            cBody,
            el("button", {
              class: "btn btn-primary",
              text: "コメント追加",
              onclick: async () => {
                if (!cBody.value.trim()) return;
                await api("/api/workbench/comments/add", {
                  method: "POST",
                  body: JSON.stringify({
                    session_id: state.activeReviewSession,
                    file_path: cFile.value.trim() || ".",
                    line_no: Number(cLine.value) || 1,
                    body: cBody.value.trim(),
                  }),
                });
                const cRes = await api(`/api/workbench/comments?session_id=${encodeURIComponent(state.activeReviewSession)}`, { method: "GET" });
                state.reviewComments = cRes.comments || [];
                await refresh();
              },
            }),
          ]),
          el("table", { class: "section-block" }, [
            el("thead", {}, [el("tr", {}, [el("th", { text: "箇所" }), el("th", { text: "コメント" }), el("th", { text: "状態" }), el("th", { text: "操作" })])]),
            el("tbody", {}, cRows.length ? cRows : [el("tr", {}, [el("td", { colspan: 4, class: "muted", text: "差分コメントはありません。" })])]),
          ]),
          el("div", { class: "wb-form section-block" }, [
            tTitle,
            el("button", {
              class: "btn btn-primary",
              text: "タスク追加",
              onclick: async () => {
                if (!tTitle.value.trim()) return;
                await api("/api/workbench/tasks/add", {
                  method: "POST",
                  body: JSON.stringify({ session_id: state.activeReviewSession, title: tTitle.value.trim() }),
                });
                const tRes = await api(`/api/workbench/tasks?session_id=${encodeURIComponent(state.activeReviewSession)}`, { method: "GET" });
                state.reviewTasks = tRes.tasks || [];
                await refresh();
              },
            }),
          ]),
          el("table", {}, [
            el("thead", {}, [el("tr", {}, [el("th", { text: "済" }), el("th", { text: "タスク" }), el("th", { text: "状態" })])]),
            el("tbody", {}, tRows.length ? tRows : [el("tr", {}, [el("td", { colspan: 3, class: "muted", text: "タスクはありません。" })])]),
          ]),
        ])
      );
    }
    root.appendChild(
      el("div", { class: "card" }, [
        el("div", { class: "section-title", text: "登録エージェント・バックエンド" }),
        el("table", {}, [
          el("thead", {}, [el("tr", {}, [el("th", { text: "Name" }), el("th", { text: "Binary" }), el("th", { text: "状態" }), el("th", { text: "説明" })])]),
          el("tbody", {}, backendRows),
        ]),
      ])
    );
  }

  function renderLedger(snap) {
    const root = document.getElementById("tab-ledger");
    clear(root);

    const scopeCards = Object.entries(snap.policy.scope_hashes).map(([scope, hash]) =>
      el("div", { class: "card" }, [el("div", { class: "section-title", text: scope }), el("div", { class: "mono strong-val", text: hash })])
    );

    const ledgerRows = snap.ledger.entries.map((entry) =>
      el("tr", {}, [
        el("td", { class: "mono", text: `#${entry.seq}` }),
        el("td", { class: "mono", text: entry.record.kind }),
        el("td", { text: entry.record.decision_id || entry.record.event_type || "—" }),
        el("td", { text: entry.record.chosen || entry.record.summary || "—" }),
        el("td", { class: "mono muted", text: `${entry.hash.slice(0, 12)}...` }),
      ])
    );

    const bb = snap.backbone || null;
    const ops = snap.corporate_ops || null;
    const res = snap.resilience || null;
    const tp = snap.trust_pack || null;
    const gr = snap.governance_runtime || null;
    const ldNar = (snap.diagnosis && snap.diagnosis.tabs && snap.diagnosis.tabs.ledger) || null;

    if (ldNar && ldNar.summary) {
      root.appendChild(
        el("div", { class: "card section-block tab-narrative" }, [
          el("div", { class: "section-title title-tight", text: "この画面の読み方（台帳・ポリシー・保持契約）" }),
          el("div", { class: "diagnosis-summary-text", text: ldNar.summary }),
        ])
      );
    }

    root.appendChild(el("div", { class: "section-title", text: "スコープ別ポリシーハッシュ (content 変更は承認を無効化しない)" }));
    root.appendChild(el("div", { class: "grid-4 section-block" }, scopeCards));

    if (bb) {
      root.appendChild(
        el("div", { class: "grid-3 section-block" }, [
          el("div", { class: "card" }, [
            el("div", { class: "section-title", text: `Policy Harness (MP-01〜${String(bb.policy_harness.rule_count || 9).padStart(2, "0")})` }),
            el("div", { class: "kpi-val", text: bb.policy_harness.ok ? "適合 (PASS)" : "違反あり (BLOCKED)" }),
            el("div", { class: "mono muted", text: `未昇格決定: ${bb.promotions.unpromoted_count || 0} / ${bb.promotions.total_decisions || 0}` }),
          ]),
          el("div", { class: "card" }, [
            el("div", { class: "section-title", text: "Unified Audit Bus" }),
            el("div", { class: "kpi-val", text: `${bb.audit_bus.entries}件` }),
            el("div", { class: "mono muted", text: `連鎖: ${bb.audit_bus.ok ? "正常 (VALID)" : "改ざん検知 (TAMPERED)"} / 日次: ${bb.audit_bus.type2.daily.count}` }),
          ]),
          el("div", { class: "card" }, [
            el("div", { class: "section-title", text: "Steering 実験台帳" }),
            el("div", { class: "kpi-val", text: `${bb.steering.topics_count}件` }),
            el("div", { class: "mono muted", text: `滞留率: ${bb.steering.stall_rate} / 再考候補: ${bb.steering.reconsideration_candidates.length}` }),
          ]),
        ])
      );
    }

    if (gr) {
      const a3 = gr.artifacts_3state || null;
      const ret = gr.retention_policy || null;
      const it = gr.incident_telemetry || null;
      const lag = gr.legal_avoidance_gate || null;
      root.appendChild(
        el("div", { class: "grid-4 section-block" }, [
          el("div", { class: "card" }, [
            el("div", { class: "section-title", text: "MP-09 法的リスク回避" }),
            el("div", { class: "mono strong-val", text: lag && lag.ok ? "追従済み (SYNCED)" : "要追従 (DRIFT)" }),
            el("div", { class: "mono muted", text: lag ? lag.detail : "未評価" }),
          ]),
          el("div", { class: "card" }, [
            el("div", { class: "section-title", text: "3状態アーティファクト評価" }),
            el("div", { class: "mono strong-val", text: a3 ? `local:${a3.counts.local} / ref:${a3.counts.git_ref} / 欠落:${a3.counts.missing}` : "非git環境" }),
            el("div", { class: "mono muted", text: a3 && a3.warning ? a3.warning : "origin/main と乖離なし" }),
          ]),
          el("div", { class: "card" }, [
            el("div", { class: "section-title", text: "データ保持・消去契約" }),
            el("div", { class: "mono strong-val", text: ret && ret.auto_expiry_enabled ? `開発 ${ret.retention_days}日保持` : "本番 無期限計測" }),
            el("div", { class: "mono muted", text: ret ? `env=${ret.environment} / mode=${ret.mode}` : "未設定" }),
          ]),
          el("div", { class: "card" }, [
            el("div", { class: "section-title", text: "インシデントモデル校正" }),
            el("div", { class: "mono strong-val", text: it ? `実績 ${it.total_records}件 / 教訓 ${it.lesson_count}件` : "実績なし" }),
            el("div", { class: "mono muted", text: "制限パスは diagnose_only 固定" }),
          ]),
        ])
      );
    }

    if (ops && res && tp) {
      root.appendChild(
        el("div", { class: "grid-3 section-block" }, [
          el("div", { class: "card" }, [
            el("div", { class: "section-title", text: "F2 Corporate Ops" }),
            el("div", { class: "mono strong-val", text: `成果物: ${ops.deliverables.done}/${ops.deliverables.total} (${ops.deliverables.completion_pct ?? "—"}%)` }),
            el("div", { class: "mono muted", text: `固定費衛生: ${ops.fixed_cost_hygiene.status} / ${ops.fixed_cost_hygiene.monthly_run_rate ?? "null"}` }),
          ]),
          el("div", { class: "card" }, [
            el("div", { class: "section-title", text: "F3 Executive Resilience" }),
            el("div", { class: "mono strong-val", text: `法定超過:${res.statutory_calendar.overdue} 30d:${res.statutory_calendar.due_30d} BCP高:${res.bcp_risks.high}` }),
            el("div", { class: "mono muted", text: `GTM: ${res.gtm_pipeline.total ?? "未計測(null)"} / 維持:${res.dilution ? res.dilution.founder_retained_pct + "%" : "—"}` }),
          ]),
          el("div", { class: "card" }, [
            el("div", { class: "section-title", text: "F5 Trust Pack" }),
            el("div", { class: "mono strong-val", text: tp.ready_for_external_share ? "共有可 (READY)" : "未達 (NOT READY)" }),
            el("div", { class: "mono muted", text: `対象領域: ${Object.keys(tp.domains).join(", ")}` }),
          ]),
        ])
      );
    }

    root.appendChild(
      el("div", { class: "card" }, [
        el("div", { class: "card-header-row" }, [
          el("div", { class: "section-title", text: "System-1 意思決定 & 監査ハッシュチェーン" }),
          el("span", { class: "status-inline" }, [
            el("span", { class: snap.ledger.ok ? "dot dot-ok" : "dot dot-err" }),
            el("span", { class: "mono", text: snap.ledger.ok ? `VALID (${snap.ledger.count})` : "TAMPERED" }),
          ]),
        ]),
        el("table", {}, [
          el("thead", {}, [el("tr", {}, [el("th", { text: "Seq" }), el("th", { text: "種別" }), el("th", { text: "ID" }), el("th", { text: "選択 / 概要" }), el("th", { text: "SHA-256" })])]),
          el("tbody", {}, ledgerRows.length ? ledgerRows : [el("tr", {}, [el("td", { colspan: 5, class: "muted", text: "台帳エントリはありません。" })])]),
        ]),
      ])
    );
  }

  function renderAll() {
    const snap = state.snapshot;
    if (!snap) return;
    renderTopbar(snap);
    renderOverview(snap);
    renderApprovals(snap);
    renderFactories(snap);
    renderLearning(snap);
    renderWorkbench(snap);
    renderLedger(snap);
  }

  function switchTab(target) {
    state.activeTab = target;
    document.querySelectorAll(".tab").forEach((b) => b.classList.toggle("active", b.getAttribute("data-tab") === target));
    document.querySelectorAll(".panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${target}`));
  }

  function renderShortcutsOverlay() {
    let existing = document.getElementById("shortcut-overlay");
    if (!state.showShortcuts) {
      if (existing) existing.remove();
      return;
    }
    if (existing) return;
    existing = el("div", { id: "shortcut-overlay", class: "shortcut-overlay" }, [
      el("div", { class: "card shortcut-modal" }, [
        el("div", { class: "card-header-row" }, [
          el("div", { class: "section-title title-tight", text: "キーボードショートカット" }),
          el("button", {
            class: "btn",
            text: "閉じる",
            onclick: () => {
              state.showShortcuts = false;
              renderShortcutsOverlay();
            },
          }),
        ]),
        el("table", {}, [
          el("tbody", {}, [
            el("tr", {}, [el("td", { class: "mono", text: "1 〜 6" }), el("td", { text: "タブを直接切替" })]),
            el("tr", {}, [el("td", { class: "mono", text: "R" }), el("td", { text: "最新スナップショットへ更新" })]),
            el("tr", {}, [el("td", { class: "mono", text: "?" }), el("td", { text: "このショートカット一覧を表示 / 非表示" })]),
            el("tr", {}, [el("td", { class: "mono", text: "Esc" }), el("td", { text: "ログ・レビューパネル / ヘルプを閉じる" })]),
          ]),
        ]),
      ]),
    ]);
    document.body.appendChild(existing);
  }

  function bindTabs() {
    const tabOrder = ["overview", "approvals", "factories", "learning", "workbench", "ledger"];
    document.querySelectorAll(".tab").forEach((btn) => {
      btn.addEventListener("click", () => switchTab(btn.getAttribute("data-tab")));
    });
    document.addEventListener("keydown", (ev) => {
      const tag = (ev.target && ev.target.tagName) || "";
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
      if (ev.key >= "1" && ev.key <= "6") {
        const next = tabOrder[Number(ev.key) - 1];
        if (next) switchTab(next);
      } else if (ev.key === "r" || ev.key === "R") {
        refresh();
      } else if (ev.key === "?") {
        state.showShortcuts = !state.showShortcuts;
        renderShortcutsOverlay();
      } else if (ev.key === "Escape") {
        if (state.showShortcuts) {
          state.showShortcuts = false;
          renderShortcutsOverlay();
        } else if (state.activeLogSession || state.activeReviewSession) {
          state.activeLogSession = null;
          state.logLines = [];
          state.activeReviewSession = null;
          state.reviewComments = [];
          state.reviewTasks = [];
          renderWorkbench(state.snapshot);
        }
      }
    });
  }

  async function boot() {
    bindTabs();
    document.getElementById("refresh-btn").addEventListener("click", refresh);
    document.getElementById("pair-form").addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const errNode = document.getElementById("pair-error");
      errNode.classList.add("hidden");
      try {
        await pairWithCode(document.getElementById("pair-code").value.trim());
      } catch (err) {
        errNode.textContent = `接続失敗: ${err.message}`;
        errNode.classList.remove("hidden");
      }
    });

    try {
      const mode = await fetch("/api/mode", { credentials: "same-origin" }).then((r) => r.json());
      document.getElementById("pair-version").textContent = `v${mode.version}`;
      if (mode.demo_mode && mode.demo_pairing_code) {
        await pairWithCode(mode.demo_pairing_code);
        return;
      }
    } catch (_err) {
      // Fall through to manual pairing screen.
    }
    document.getElementById("pair-screen").classList.remove("hidden");
  }

  boot();
})();
