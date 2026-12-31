(() => {
  const byId = (id) => document.getElementById(id);
  const $ = {};
  [
    "gaugeArc", "kpiScore", "kpiGrade", "resetGaugeBtn", "scoreSubtext",
    "kpiPayroll", "kpiPayrollSub", "kpiFlagged", "kpiFlaggedSub",
    "kpiRemediation", "kpiRemediationSub", "kpiTurnover", "kpiTurnoverSub",
    "headcountPill", "deptBars", "quarterSegmented", "strategySegmented",
    "budgetSummary", "budgetChart", "simForm", "simEmployee", "simMode",
    "simValue", "simSlider", "simSliderMin", "simSliderMax", "simResult",
    "severityChips", "alertsTableBody", "importForm", "payrollFile",
    "mappingFile", "refreshBtn", "toast", "toastText", "detailModal",
    "modalTitle", "modalSubtitle", "modalBody", "modalCloseBtn", "modalSimBtn",
  ].forEach((id) => ($[id] = byId(id)));

  const state = {
    report: null,
    quarters: 4,
    strategy: "risk_prioritized",
    severity: "all",
    lastEmpId: null,
    simTimer: 0,
    toastTimer: 0,
    simAbort: null,
    raf: new Map(),
  };

  const CIRC = 2 * Math.PI * 50;
  const reduced = () => matchMedia?.("(prefers-reduced-motion: reduce)").matches;
  const money = (v, c = "USD") => {
    try { return new Intl.NumberFormat("en-US", { style: "currency", currency: c, maximumFractionDigits: 0 }).format(v || 0); }
    catch { return `${c} ${Math.round(v || 0).toLocaleString()}`; }
  };
  const sColor = (s) => (s >= 85 ? "#059669" : s >= 70 ? "#2563eb" : s >= 55 ? "#d97706" : "#dc2626");
  const sGrade = (s) => (s >= 90 ? "A" : s >= 80 ? "B" : s >= 70 ? "C" : s >= 60 ? "D" : "F");
  const badge = (v) => `badge badge-${String(v || "healthy").toLowerCase()}`;
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

  function animNum(el, target, fmt, ms = 640) {
    if (!el) return;
    const prev = state.raf.get(el);
    if (prev) cancelAnimationFrame(prev);
    const from = Number(el.dataset.v || 0);
    const to = Number(target || 0);
    el.dataset.v = String(to);
    if (reduced() || ms <= 0 || Math.abs(to - from) < 0.01) {
      el.textContent = fmt(to);
      return;
    }
    const t0 = performance.now();
    const tick = (now) => {
      const p = Math.min(1, (now - t0) / ms);
      el.textContent = fmt(from + (to - from) * (1 - (1 - p) ** 3));
      if (p < 1) state.raf.set(el, requestAnimationFrame(tick));
      else { el.textContent = fmt(to); state.raf.delete(el); }
    };
    state.raf.set(el, requestAnimationFrame(tick));
  }

  function toast(msg, err = false) {
    $.toastText.textContent = msg;
    $.toast.className = `toast is-visible${err ? " is-error" : ""}`;
    clearTimeout(state.toastTimer);
    state.toastTimer = setTimeout(() => $.toast.classList.remove("is-visible"), 3600);
  }

  function pulse(el) {
    if (!el || reduced()) return;
    el.classList.remove("delta-pulse");
    void el.offsetWidth;
    el.classList.add("delta-pulse");
  }

  function setGauge(score, grade, preview = false) {
    const val = clamp(Number(score || 0), 0, 100);
    $.gaugeArc.style.strokeDashoffset = (CIRC * (1 - val / 100)).toFixed(2);
    $.gaugeArc.style.stroke = sColor(val);
    animNum($.kpiScore, val, (v) => v.toFixed(1), 680);
    $.kpiGrade.textContent = `Grade ${grade || sGrade(val)}`;
    $.resetGaugeBtn.classList.toggle("hidden", !preview);
  }

  function animateBars(root, selector, prop) {
    requestAnimationFrame(() => {
      root.querySelectorAll(selector).forEach((el) => {
        el.style.transform = `${prop}(${el.dataset.s})`;
      });
    });
  }

  function renderSummary(report) {
    const s = report.summary;
    const c = s.reporting_currency;
    setGauge(s.equity_health_score, s.equity_grade, false);
    $.scoreSubtext.textContent = `Outliers ${s.score_breakdown.outlier_health_score} · Spread ${s.score_breakdown.dispersion_health_score} · Perf ${s.score_breakdown.performance_alignment_score}`;
    animNum($.kpiPayroll, s.total_payroll, (v) => money(v, c));
    $.kpiPayrollSub.textContent = `Avg compa-ratio ${s.avg_compa_ratio.toFixed(2)} across ${s.total_employees} staff`;
    animNum($.kpiFlagged, s.flagged_count, (v) => String(Math.round(v)), 480);
    $.kpiFlaggedSub.textContent = `${s.critical_count} critical · ${s.warning_count} warning · ${s.overpaid_count} overpaid`;
    animNum($.kpiRemediation, s.total_remediation_cost, (v) => money(v, c));
    $.kpiRemediationSub.textContent = `${s.remediation_pct_of_payroll}% of total annual payroll`;
    animNum($.kpiTurnover, s.total_turnover_exposure, (v) => money(v, c));
    $.kpiTurnoverSub.textContent = `Expected annual loss: ${money(s.total_expected_attrition_loss, c)}`;
    $.headcountPill.textContent = `${s.total_employees} employees`;
  }

  function renderDepartments(report) {
    const c = report.summary.reporting_currency;
    $.deptBars.innerHTML = report.departments.map((d) =>
      `<div class="dept-row">
        <div class="dept-top"><strong>${d.department} <span class="muted">(${d.headcount})</span></strong><span><strong>${d.equity_health_score.toFixed(1)}</strong> · Compa ${d.avg_compa_ratio.toFixed(2)} · Gap ${money(d.remediation_total, c)}</span></div>
        <div class="track"><div class="fill" data-s="${clamp(d.equity_health_score / 100, 0.02, 1).toFixed(3)}" style="background:${sColor(d.equity_health_score)}"></div></div>
      </div>`
    ).join("");
    animateBars($.deptBars, ".fill", "scaleX");
  }

  function renderAlerts(report) {
    const c = report.summary.reporting_currency;
    const map = new Map(report.employees.map((e) => [e.employee_id, e]));
    const rows = report.alerts.filter((a) => state.severity === "all" || a.severity === state.severity);
    $.alertsTableBody.innerHTML = rows.length
      ? rows.map((a, i) => {
          const perf = map.get(a.employee_id)?.performance_rating.toFixed(1) ?? "—";
          return `<tr class="row-reveal" style="--r:${Math.min(i, 12)}">
            <td><strong>${a.employee_id}</strong><div class="muted">${a.department}</div></td>
            <td>${a.role}<div class="muted">${a.level}</div></td>
            <td>${money(a.normalized_base_pay, c)}</td>
            <td><strong>${a.compa_ratio.toFixed(2)}</strong></td>
            <td>${perf}</td>
            <td><span class="${badge(a.severity)}">${a.severity}</span></td>
            <td><strong>${a.flight_risk_score.toFixed(0)}</strong> <span class="${badge(a.flight_risk_tier)}">${a.flight_risk_tier}</span></td>
            <td>${a.remediation_gap > 0 ? money(a.remediation_gap, c) : "—"}</td>
            <td>${money(a.estimated_turnover_cost, c)}</td>
            <td><div class="row-actions">
              <button class="btn btn-ghost btn-sm" type="button" data-detail="${a.employee_id}">Details</button>
              <button class="btn btn-primary btn-sm" type="button" data-sim="${a.employee_id}">Simulate</button>
            </div></td>
          </tr>`;
        }).join("")
      : `<tr><td colspan="10" class="muted">No flagged employees match this filter.</td></tr>`;
  }

  function populateEmployees(report) {
    const cur = $.simEmployee.value;
    $.simEmployee.innerHTML = report.employees.map((e) =>
      `<option value="${e.employee_id}">${e.employee_id} — ${e.role} (${e.level}) · ${e.department} [${e.compa_ratio.toFixed(2)}]</option>`
    ).join("");
    $.simEmployee.value = report.employees.some((e) => e.employee_id === cur)
      ? cur
      : report.alerts[0]?.employee_id || report.employees[0]?.employee_id || "";
    syncSlider();
  }

  function syncSlider() {
    if (!state.report) return;
    const mode = $.simMode.value;
    const c = state.report.summary.reporting_currency;
    const emp = state.report.employees.find((e) => e.employee_id === $.simEmployee.value);
    let min = -5, max = 40, step = 0.5, lo = "-5%", hi = "+40%", fallback = 15;
    if (mode === "raise_amount") {
      min = 0; max = 60000; step = 500; lo = money(0, c); hi = money(60000, c); fallback = 15000;
    } else if (mode === "proposed_base_pay" && emp) {
      min = Math.round(emp.base_pay * 0.85 / 500) * 500;
      max = Math.round(emp.base_pay * 1.45 / 500) * 500;
      step = 500; lo = money(min, c); hi = money(max, c);
      fallback = Math.round(emp.remediation_gap > 0 ? emp.target_base_pay : emp.base_pay * 1.1);
    }
    Object.assign($.simSlider, { min, max, step });
    $.simValue.step = step;
    $.simSliderMin.textContent = lo;
    $.simSliderMax.textContent = hi;
    const v = Number($.simValue.value);
    if (Number.isNaN(v) || v < min || v > max) $.simValue.value = fallback;
    $.simSlider.value = $.simValue.value;
  }

  function openModal(id) {
    const rec = state.report?.employees.find((e) => e.employee_id === id);
    if (!rec) return;
    const c = state.report.summary.reporting_currency;
    const reasons = state.report.alerts.find((a) => a.employee_id === id)?.flag_reasons || rec.flag_reasons || [];
    const labels = { pay_lag: ["Pay Lag", 50], performance_demand: ["Performance Demand", 25], tenure_curve: ["Tenure Curve", 15], peer_compression: ["Peer Compression", 10] };
    state.lastEmpId = id;
    $.modalTitle.textContent = `${rec.employee_id} — ${rec.role}`;
    $.modalSubtitle.textContent = `${rec.department} · ${rec.level} · Tenure ${rec.tenure_months} mo · Rating ${rec.performance_rating.toFixed(1)}/5.0`;
    $.modalBody.innerHTML =
      `<div class="mini-kpis">
        <div class="mini-kpi"><span>Current Pay</span><strong>${money(rec.normalized_base_pay, c)}</strong></div>
        <div class="mini-kpi"><span>Compa-Ratio</span><strong>${rec.compa_ratio.toFixed(2)}</strong></div>
        <div class="mini-kpi"><span>Flight Risk</span><strong>${rec.flight_risk_score.toFixed(1)} (${rec.flight_risk_tier})</strong></div>
      </div>
      ${reasons.length ? `<ul class="sim-notes">${reasons.map((r) => `<li>${r}</li>`).join("")}</ul>` : `<p class="muted">No active equity flags.</p>`}
      <div class="stack-md">${Object.entries(rec.flight_risk_factors || {}).map(([k, v]) => {
        const [lbl, mx] = labels[k] || [k, 50];
        const s = clamp(Number(v) / mx, 0.02, 1);
        return `<div class="morph-card"><div class="morph-head"><span>${lbl}</span><span>${Number(v).toFixed(1)} / ${mx} pts</span></div><div class="track"><div class="fill" data-s="${s.toFixed(3)}" style="background:${s > 0.65 ? "#dc2626" : "#2563eb"}"></div></div></div>`;
      }).join("")}</div>`;
    $.detailModal.classList.remove("hidden");
    requestAnimationFrame(() => {
      $.detailModal.classList.add("is-open");
      animateBars($.detailModal, ".fill", "scaleX");
    });
  }

  function closeModal() {
    $.detailModal.classList.remove("is-open");
    setTimeout(() => { if (!$.detailModal.classList.contains("is-open")) $.detailModal.classList.add("hidden"); }, reduced() ? 0 : 250);
  }

  function triggerSim(id) {
    const a = state.report?.alerts.find((x) => x.employee_id === id);
    if (!id || !state.report) return;
    $.simEmployee.value = id;
    $.simMode.value = a?.remediation_gap > 0 ? "proposed_base_pay" : "raise_percent";
    $.simValue.value = a?.remediation_gap > 0 ? Math.round(a.target_base_pay) : 10;
    syncSlider();
    $.simForm.scrollIntoView({ behavior: reduced() ? "auto" : "smooth", block: "center" });
    runSim();
  }

  async function loadBudget() {
    const res = await fetch("/budget-plan", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ quarters: state.quarters, strategy: state.strategy }),
    });
    if (!res.ok) return;
    const p = await res.json();
    const c = p.reporting_currency;
    if (!$.budgetSummary.children.length) {
      $.budgetSummary.innerHTML = `<div class="mini-kpi"><span>Total Annualized</span><strong id="budTotal">—</strong></div><div class="mini-kpi"><span>Year 1 Cash</span><strong id="budCash">—</strong></div><div class="mini-kpi"><span>Expected ROI</span><strong id="budRoi">—</strong></div>`;
      $.budTotal = byId("budTotal");
      $.budCash = byId("budCash");
      $.budRoi = byId("budRoi");
    }
    animNum($.budTotal, p.total_annualized_remediation, (v) => money(v, c), 400);
    animNum($.budCash, p.year1_total_cash_impact, (v) => money(v, c), 400);
    animNum($.budRoi, p.roi_multiple, (v) => `${v.toFixed(2)}×`, 400);

    const mx = Math.max(1, ...p.schedule.map((q) => q.annualized_raise_added));
    $.budgetChart.innerHTML = p.schedule.map((q) =>
      `<div class="q-col"><div class="q-bar-wrap" title="Cash impact: ${money(q.quarter_cash_impact, c)}"><div class="q-bar" data-s="${clamp(q.annualized_raise_added / mx, 0.05, 1).toFixed(3)}"></div></div><div class="q-label">${q.quarter}</div><div class="q-meta">${money(q.annualized_raise_added, c)}<br>${q.employees_count} emp · ${q.cumulative_risk_reduction_pct}% risk</div></div>`
    ).join("");
    animateBars($.budgetChart, ".q-bar", "scaleY");
  }

  async function runSim(e) {
    if (e) e.preventDefault();
    const employee_id = $.simEmployee.value;
    const value = Number($.simValue.value);
    if (!employee_id || Number.isNaN(value)) return;
    state.simAbort?.abort();
    const ctrl = (state.simAbort = new AbortController());
    let res;
    try {
      res = await fetch("/simulate-raise", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        signal: ctrl.signal,
        body: JSON.stringify({ employee_id, [$.simMode.value]: value }),
      });
    } catch (err) {
      if (err.name !== "AbortError") toast(`Simulation error: ${err.message}`, true);
      return;
    }
    if (!res.ok) {
      toast((await res.json().catch(() => ({}))).detail || "Simulation failed.", true);
      return;
    }
    const r = await res.json();
    const c = r.reporting_currency;
    setGauge(r.new_company_health_score, sGrade(r.new_company_health_score), true);

    const cCol = r.new_compa_ratio < 0.9 ? "#d97706" : r.new_compa_ratio > 1.15 ? "#7c3aed" : "#059669";
    const rCol = r.new_flight_risk_score >= 55 ? "#dc2626" : r.new_flight_risk_score >= 30 ? "#d97706" : "#059669";
    $.simResult.className = "sim-result";
    $.simResult.innerHTML =
      `<div class="sim-delta-grid">
        <div class="mini-kpi sim-p"><span>Base Pay</span><strong>${money(r.old_base_pay, c)} → ${money(r.new_base_pay, c)}</strong><small class="muted"> (${r.raise_percent >= 0 ? "+" : ""}${r.raise_percent.toFixed(1)}%)</small></div>
        <div class="mini-kpi sim-p"><span>Compa-Ratio</span><strong>${r.old_compa_ratio.toFixed(2)} → ${r.new_compa_ratio.toFixed(2)}</strong><small class="muted"> ${r.old_severity} → ${r.new_severity}</small></div>
        <div class="mini-kpi sim-p"><span>Flight Risk</span><strong>${r.old_flight_risk_score.toFixed(1)} → ${r.new_flight_risk_score.toFixed(1)}</strong><small class="muted"> Loss delta ${money(-r.expected_loss_reduction, c)}</small></div>
        <div class="mini-kpi sim-p"><span>Company Health Score</span><strong>${r.old_company_health_score.toFixed(1)} → ${r.new_company_health_score.toFixed(1)}</strong><small class="muted"> Dept avg ${r.old_department_avg_compa.toFixed(2)} → ${r.new_department_avg_compa.toFixed(2)}</small></div>
      </div>
      <div class="sim-bar-grid">
        <div class="morph-card"><div class="morph-head"><span>Projected Compa-Ratio</span><span>${r.new_compa_ratio.toFixed(2)}</span></div><div class="track"><div id="simCompaBar" class="fill" data-s="${clamp(r.new_compa_ratio / 1.3, 0.04, 1).toFixed(3)}" style="background:${cCol}"></div></div></div>
        <div class="morph-card"><div class="morph-head"><span>Projected Flight Risk</span><span>${r.new_flight_risk_score.toFixed(1)} / 100</span></div><div class="track"><div id="simRiskBar" class="fill" data-s="${clamp(r.new_flight_risk_score / 100, 0.04, 1).toFixed(3)}" style="background:${rCol}"></div></div></div>
      </div>
      <ul class="sim-notes">${r.recommendation_notes.map((n) => `<li>${n}</li>`).join("")}</ul>
      ${r.affected_peers.length ? `<div class="table-wrap"><table><thead><tr><th>Band Peer</th><th>Ratio vs Band Median</th><th>Delta</th><th>Status</th></tr></thead><tbody>${r.affected_peers.map((p) => `<tr><td><strong>${p.employee_id}</strong> (${p.department})</td><td>${p.old_compa_ratio.toFixed(2)} → <strong>${p.new_compa_ratio.toFixed(2)}</strong></td><td>${p.compa_ratio_delta >= 0 ? "+" : ""}${p.compa_ratio_delta.toFixed(3)}</td><td>${p.newly_flagged ? '<span class="badge badge-warning">Ripple Alert</span>' : `<span class="${badge(p.new_severity)}">${p.new_severity}</span>`}</td></tr>`).join("")}</tbody></table></div>` : ""}`;
    animateBars($.simResult, ".fill", "scaleX");
    $.simResult.querySelectorAll(".sim-p").forEach(pulse);
  }

  async function runAudit(notify = false) {
    try {
      const res = await fetch("/audit", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: '{"persist_snapshot":false}',
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) return toast(body.detail || "Unable to run audit.", true);
      state.report = body.report;
      renderSummary(body.report);
      renderDepartments(body.report);
      renderAlerts(body.report);
      populateEmployees(body.report);
      await loadBudget();
      if (notify) toast(`Audit refreshed · Health Score ${body.report.summary.equity_health_score.toFixed(1)}`);
    } catch (err) {
      toast(`Network error: ${err.message}`, true);
    }
  }

  async function handleImport(e) {
    e.preventDefault();
    if (!$.payrollFile.files.length) return;
    const fd = new FormData();
    fd.append("file", $.payrollFile.files[0]);
    if ($.mappingFile.files.length) fd.append("mapping_file", $.mappingFile.files[0]);
    const res = await fetch("/import", { method: "POST", body: fd });
    const body = await res.json().catch(() => ({}));
    if (!res.ok) return toast(body.detail || "Import failed.", true);
    toast(`Imported ${body.imported_count}/${body.total_rows} rows (${body.inserted_count} new, ${body.updated_count} updated, ${body.failed_count} failed).`, body.failed_count > 0);
    $.payrollFile.value = "";
    $.mappingFile.value = "";
    await runAudit(false);
  }

  function bindSeg(el, onPick) {
    const btns = Array.from(el.querySelectorAll(".seg-opt"));
    el.addEventListener("click", (e) => {
      const btn = e.target.closest(".seg-opt");
      if (!btn) return;
      el.dataset.index = String(btns.indexOf(btn));
      btns.forEach((b) => {
        const on = b === btn;
        b.classList.toggle("is-active", on);
        b.setAttribute("aria-checked", String(on));
      });
      onPick(btn.dataset.value);
    });
  }

  // Delegated listeners (minimal footprint)
  $.refreshBtn.addEventListener("click", () => runAudit(true));
  $.resetGaugeBtn.addEventListener("click", () => {
    if (!state.report) return;
    setGauge(state.report.summary.equity_health_score, state.report.summary.equity_grade, false);
    toast("Gauge reset to live audit score");
  });
  $.severityChips.addEventListener("click", (e) => {
    const chip = e.target.closest(".chip");
    if (!chip) return;
    state.severity = chip.dataset.severity;
    $.severityChips.querySelectorAll(".chip").forEach((c) => c.classList.toggle("is-active", c === chip));
    if (state.report) renderAlerts(state.report);
  });
  $.alertsTableBody.addEventListener("click", (e) => {
    const det = e.target.closest("[data-detail]");
    if (det) return openModal(det.dataset.detail);
    const sim = e.target.closest("[data-sim]");
    if (sim) triggerSim(sim.dataset.sim);
  });
  bindSeg($.quarterSegmented, (v) => { state.quarters = Number(v); loadBudget(); });
  bindSeg($.strategySegmented, (v) => { state.strategy = v; loadBudget(); });

  $.simEmployee.addEventListener("change", syncSlider);
  $.simMode.addEventListener("change", syncSlider);
  $.simValue.addEventListener("input", (e) => { $.simSlider.value = e.target.value; });
  $.simSlider.addEventListener("pointerdown", () => $.simSlider.classList.add("is-dragging"));
  ["pointerup", "pointercancel", "mouseleave"].forEach((ev) =>
    $.simSlider.addEventListener(ev, () => $.simSlider.classList.remove("is-dragging"))
  );
  $.simSlider.addEventListener("input", (e) => {
    $.simValue.value = e.target.value;
    clearTimeout(state.simTimer);
    state.simTimer = setTimeout(() => runSim(), 130);
  });
  $.simForm.addEventListener("submit", runSim);
  $.importForm.addEventListener("submit", handleImport);
  $.modalCloseBtn.addEventListener("click", closeModal);
  $.detailModal.addEventListener("click", (e) => { if (e.target === $.detailModal) closeModal(); });
  $.modalSimBtn.addEventListener("click", () => { closeModal(); if (state.lastEmpId) triggerSim(state.lastEmpId); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeModal(); });

  runAudit(false);
})();
