/* TraceLeaf Dashboard — Giao diện quan sát LLM
 * JavaScript ES6+, tích hợp Chart.js, dòng thời gian Waterfall và bảng chi tiết,
 * SSE Change Streams thời gian thực, điều hướng bằng URL hash, hộp thoại và thông báo không chặn.
 */
"use strict";

const $ = (id) => document.getElementById(id);
const fmt$ = (n) => (n == null ? "-" : Number(n).toFixed(5));
const fmtT = (iso) => {
  if (!iso) return "-";
  const d = new Date(iso);
  return d.toLocaleString("vi-VN");
};

// Tạo nhãn trạng thái giao diện
function pill(text, kind) {
  return `<span class="badge badge-${kind}">${text}</span>`;
}

function statusPill(s) {
  if (s === "OK" || s === "success") return pill("SUCCESS", "success");
  if (s === "CIRCUIT_OPEN" || s === "circuit_open") return pill("CIRCUIT_OPEN", "danger");
  return pill(s || "-", "warning");
}

function flagPill(f) {
  if (f == null) return "-";
  return f ? pill("⚑ Ảo giác", "danger") : pill("Bình thường", "success");
}

function kindPill(kind) {
  const k = String(kind || "").toUpperCase();
  if (k === "LLM") return `<span class="badge badge-llm">LLM</span>`;
  if (k === "TOOL") return `<span class="badge badge-tool">TOOL</span>`;
  return `<span class="badge badge-chain">${k || "SPAN"}</span>`;
}

// --- Thông báo và hộp thoại xác nhận ---
function showToast(message, type = "info") {
  const box = $("toastBox");
  if (!box) return;
  const t = document.createElement("div");
  t.className = `toast ${type}`;
  t.innerHTML = `<span>${message}</span>`;
  box.appendChild(t);
  setTimeout(() => {
    t.style.opacity = "0";
    t.style.transform = "translateX(20px)";
    t.style.transition = "all 0.2s ease";
    setTimeout(() => t.remove(), 250);
  }, 3500);
}

function showConfirm(title, message, onConfirm) {
  const modal = $("confirmModal");
  if (!modal) {
    if (window.confirm(`${title}\n${message}`)) onConfirm();
    return;
  }
  $("modalTitle").textContent = title;
  $("modalMessage").innerHTML = message;
  modal.style.display = "flex";

  const close = () => {
    modal.style.display = "none";
    $("modalConfirmBtn").onclick = null;
    $("modalCancelBtn").onclick = null;
    $("modalCloseBtn").onclick = null;
  };

  $("modalCloseBtn").onclick = close;
  $("modalCancelBtn").onclick = close;
  $("modalConfirmBtn").onclick = () => {
    close();
    onConfirm();
  };
}

// --- Điều hướng và URL hash ---
const PAGE_TITLES = {
  overview: "Tổng quan hệ thống",
  history: "Lịch sử chi phí & chất lượng",
  traces: "Truy vết Traces & Spans",
  hal: "Hàng đợi kiểm duyệt ảo giác",
  budget: "Ngân sách & Guardrails",
  pricing: "Bảng giá & Mô phỏng",
  nosql: "Tối ưu hóa MongoDB & Phân tích NoSQL",
  integrity: "Toàn vẹn dữ liệu",
  live: "Phiên trực tiếp OpenCode",
};

function switchPage(page, updateHash = true) {
  const btn = document.querySelector(`.nav button[data-page="${page}"]`);
  if (!btn) return;

  document.querySelectorAll(".nav button").forEach((b) => b.classList.remove("active"));
  btn.classList.add("active");

  document.querySelectorAll(".page").forEach((p) => p.classList.remove("active"));
  const target = $("page-" + page);
  if (target) target.classList.add("active");

  if ($("crumbCurrent")) {
    $("crumbCurrent").textContent = PAGE_TITLES[page] || page;
  }

  if (updateHash && window.location.hash !== `#${page}`) {
    history.pushState(null, null, `#${page}`);
  }

  loadPage(page);
}

function handleHashChange() {
  const hash = window.location.hash.slice(1);
  if (!hash) {
    switchPage("overview", false);
    return;
  }
  if (hash.startsWith("trace/")) {
    const traceId = decodeURIComponent(hash.slice(6));
    switchPage("traces", false);
    openTrace(traceId);
    return;
  }
  if (["overview", "history", "traces", "hal", "budget", "pricing", "nosql", "integrity", "live"].includes(hash)) {
    switchPage(hash, false);
  } else {
    switchPage("overview", false);
  }
}

$("nav").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b || !b.dataset.page) return;
  switchPage(b.dataset.page, true);
});

window.addEventListener("hashchange", handleHashChange);

// --- Chuyển giao diện sáng tối ---
$("theme").addEventListener("click", () => {
  const dark = document.documentElement.dataset.theme !== "dark";
  document.documentElement.dataset.theme = dark ? "dark" : "";
  localStorage.setItem("tl-theme", dark ? "dark" : "");
  updateThemeButton(dark);
  if (window._reportData) renderCharts(window._reportData, window._overviewData);
  if (activePage() === "history" && _historyData) renderHistoryCharts(_historyData);
});

function updateThemeButton(isDark) {
  const btn = $("theme");
  if (!btn) return;
  const label = btn.querySelector("span");
  if (label) label.textContent = isDark ? "Chế độ sáng" : "Chế độ tối";
  const icon = $("themeIcon");
  if (icon) {
    icon.setAttribute("data-lucide", isDark ? "sun" : "moon");
  }
  refreshIcons();
}

if (localStorage.getItem("tl-theme") === "dark") {
  document.documentElement.dataset.theme = "dark";
  updateThemeButton(true);
}

// Đóng ngăn dự phòng
$("drawerClose").addEventListener("click", () => $("drawer").classList.remove("open"));
function openDrawer(title, html) {
  $("drawerTitle").textContent = title || "Chi tiết";
  $("drawerBody").innerHTML = html;
  $("drawer").classList.add("open");
}

// --- Tổng quan: chỉ số, biểu đồ, trace nổi bật, cảnh báo ---
let _chartLatency = null;
let _chartTokens = null;
let _chartWorkload = null;
let _chartCost = null;

async function loadOverview() {
  try {
    const [overviewData, reportData] = await Promise.all([
      (await fetch("/api/overview")).json(),
      (await fetch("/api/report")).json(),
    ]);

    window._reportData = reportData;
    window._overviewData = overviewData;
    const c = overviewData.counts || {};
    const b = overviewData.budget || {};
    const tok = overviewData.token_economics || {};
    const health = overviewData.health || {};
    const allBudgets = overviewData.all_budgets || (b.workspace_id ? [b] : []);

    const cacheHitPct = tok.cache_hit_pct ?? 0;
    const trustScorePct = health.trust_score_pct ?? 100;
    const totalCostUsd = tok.total_cost_usd ?? (b.spend_usd ?? 0);

    // Cập nhật nhãn trên đầu trang
    if ($("cacheSavingsBadge")) $("cacheSavingsBadge").textContent = `${cacheHitPct}%`;
    if ($("headerBreakerBadge")) {
      const isBreakerOpen = allBudgets.some((bg) => bg.breaker_open) || b.breaker_open;
      $("headerBreakerBadge").textContent = isBreakerOpen ? "NGẮT MẠCH" : "BÌNH THƯỜNG";
      $("headerBreakerBadge").className = `badge ${isBreakerOpen ? "badge-danger" : "badge-success"}`;
    }

    // 1. Thẻ KPI (6 chỉ số tổng hợp)
    $("kpis").innerHTML = [
      { title: "Tổng số Traces", val: (c.traces ?? 0).toLocaleString(), sub: "Phiên hội thoại & chuỗi tác vụ" },
      { title: "Tổng số Spans", val: (c.spans ?? 0).toLocaleString(), sub: `${c.completed ?? 0} hoàn tất · ${c.pending ?? 0} chờ` },
      { title: "Tổng Chi phí LLM", val: "$" + fmt$(totalCostUsd), sub: `Từ ${(tok.input_tokens || 0).toLocaleString()} tokens` },
      { title: "Tỷ lệ Cache Hit", val: `${cacheHitPct}%`, sub: `${(tok.cache_read_tokens || 0).toLocaleString()} tokens từ cache` },
      { title: "Độ Tin cậy (Trust)", val: `${trustScorePct}%`, sub: `${health.flagged || 0} cờ / ${health.evaluated || 0} đã thẩm định` },
      { title: "Cảnh báo Guardrail", val: (c.alerts ?? 0).toLocaleString(), sub: "Ngưỡng ngân sách & breaker" },
    ]
      .map(
        (k) => `
      <div class="kpi-card">
        <div class="kpi-title">${k.title}</div>
        <div class="kpi-value">${k.val}</div>
        <div class="kpi-sub">${k.sub}</div>
      </div>`
      )
      .join("");

    // 2. Bảng ngân sách nhiều workspace
    $("budgetBox").innerHTML = `
      <div style="display:flex; flex-direction:column; gap:12px;">
        ${allBudgets
          .map((bg) => {
            const pct = Math.min(100, (bg.ratio || 0) * 100);
            const barClass = pct >= 100 ? "danger" : pct >= 80 ? "warn" : "";
            return `
            <div style="background:var(--bg-subtle); border:1px solid var(--line); border-radius:var(--radius-sm); padding:10px 14px;">
              <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:4px;">
                <span class="mono font-semibold" style="font-size:13px; color:var(--ink);">${bg.workspace_id}</span>
                <span class="badge ${bg.breaker_open ? "badge-danger" : "badge-success"}">${bg.breaker_open ? "NGẮT (OPEN)" : "BÌNH THƯỜNG"}</span>
              </div>
              <div style="display:flex; justify-content:space-between; align-items:baseline; font-size:12px;">
                <span class="num font-semibold">$${bg.spend_usd} / $${bg.limit_usd} USD</span>
                <span class="num font-semibold">${pct.toFixed(1)}%</span>
              </div>
              <div class="progress-bar" style="margin:6px 0;"><div class="progress-fill ${barClass}" style="width:${pct}%"></div></div>
              <div style="font-size:11.5px; color:var(--muted);">
                Ngưỡng đã chạm: <b>${(bg.triggered || []).join(", ") || "Chưa có"}</b>
              </div>
            </div>`;
          })
          .join("")}
      </div>
    `;

    // 3. Bảng điểm sức khỏe và độ tin cậy
    const avgScore = health.avg_hallucination_score ?? 0;
    const scoreColor = avgScore >= 0.7 ? "var(--danger)" : avgScore >= 0.3 ? "var(--warn)" : "var(--primary)";
    $("healthBox").innerHTML = `
      <div style="display:flex; flex-direction:column; gap:12px;">
        <div style="display:flex; justify-content:space-between; align-items:center; padding:12px 14px; background:var(--bg-subtle); border:1px solid var(--line); border-radius:var(--radius-sm);">
          <div>
            <div style="font-size:11px; text-transform:uppercase; font-weight:700; color:var(--muted);">Chỉ số Tin cậy Hệ thống (Trust Score)</div>
            <div style="font-size:26px; font-weight:700; color:var(--primary); line-height:1.2;">${trustScorePct}%</div>
            <div style="font-size:11.5px; color:var(--muted); margin-top:2px;">Điểm NLI trung bình: <b style="color:${scoreColor};">${avgScore}</b> / 1.0 (Ngưỡng an toàn &lt; 0.3)</div>
          </div>
          <div style="text-align:right;">
            <span class="badge ${health.flagged > 0 ? "badge-danger" : "badge-success"}" style="font-size:12px;">
              ${health.flagged > 0 ? `⚑ ${health.flagged} Ảo giác` : "✓ 100% An toàn"}
            </span>
          </div>
        </div>

        <div style="display:grid; grid-template-columns: 1fr 1fr; gap:10px;">
          <div style="padding:10px 12px; background:var(--bg-subtle); border:1px solid var(--line); border-radius:var(--radius-sm);">
            <div style="font-size:11px; color:var(--muted); text-transform:uppercase; font-weight:600;">Đã thẩm định qua NLI</div>
            <div style="font-size:18px; font-weight:700;" class="num">${health.evaluated ?? 0} spans</div>
            <div style="font-size:11px; color:var(--muted);">${c.spans > 0 ? ((health.evaluated / c.spans) * 100).toFixed(0) : 0}% tổng lưu lượng</div>
          </div>
          <div style="padding:10px 12px; background:var(--bg-subtle); border:1px solid var(--line); border-radius:var(--radius-sm);">
            <div style="font-size:11px; color:var(--muted); text-transform:uppercase; font-weight:600;">Trace bị cờ ảo giác</div>
            <div style="font-size:18px; font-weight:700; color:${c.hallucination_traces > 0 ? "var(--danger)" : "var(--primary)"};" class="num">
              ${c.hallucination_traces ?? 0}
            </div>
            <div style="font-size:11px; color:var(--muted);">${c.hallucination_traces > 0 ? "Cần người dùng review" : "Không phát hiện lỗi"}</div>
          </div>
        </div>
      </div>
    `;

    // 4. Các trace tốn kém nhất
    $("topBox").innerHTML = `
      <table>
        <thead>
          <tr>
            <th>Trace ID</th>
            <th>Workspace</th>
            <th class="n">Chi phí</th>
            <th>Trạng thái</th>
          </tr>
        </thead>
        <tbody>
          ${
            overviewData.top_traces && overviewData.top_traces.length
              ? overviewData.top_traces
                  .map(
                    (t) => `
                <tr data-trace="${t._id}">
                  <td class="mono font-semibold" style="color:var(--primary);">${t._id}</td>
                  <td>${t.workspace_id || "-"}</td>
                  <td class="n num font-semibold text-emerald">$${fmt$(t.total_cost_usd)}</td>
                  <td>${statusPill(t.status)}</td>
                </tr>`
                  )
                  .join("")
              : `<tr><td colspan="4"><div class="empty-state">Chưa có trace nào.</div></td></tr>`
          }
        </tbody>
      </table>`;

    document.querySelectorAll("#topBox tr[data-trace]").forEach((r) =>
      r.addEventListener("click", () => openTrace(r.dataset.trace))
    );

    // 5. Bảng cảnh báo gần đây
    $("alertsBox").innerHTML = `
      <table>
        <thead>
          <tr>
            <th>Mức độ</th>
            <th>Workspace</th>
            <th class="n">Tỷ lệ</th>
            <th>Thời điểm</th>
            <th>Thông điệp</th>
          </tr>
        </thead>
        <tbody>
          ${
            overviewData.recent_alerts && overviewData.recent_alerts.length
              ? overviewData.recent_alerts
                  .map(
                    (a) => `
                <tr>
                  <td>${pill(a.level, a.level === "CIRCUIT_BREAKER" ? "danger" : "warning")}</td>
                  <td class="mono">${a.workspace_id || "-"}</td>
                  <td class="n num">${a.ratio != null ? (Number(a.ratio) * 100).toFixed(1) + "%" : "-"}</td>
                  <td>${fmtT(a.at)}</td>
                  <td>${a.message || a.reason || "-"}</td>
                </tr>`
                  )
                  .join("")
              : `<tr><td colspan="5"><div class="empty-state">Không có cảnh báo nào — hệ thống đang hoạt động an toàn.</div></td></tr>`
          }
        </tbody>
      </table>`;

    // 6. Hiển thị bảng báo cáo model
    renderReportTable(reportData);

    // 7. Hiển thị cả 4 biểu đồ
    renderCharts(reportData, overviewData);

    refreshIcons();
  } catch (err) {
    showToast("Lỗi tải tổng quan: " + err.message, "error");
  }
}

if ($("btnRefreshOverview")) {
  $("btnRefreshOverview").addEventListener("click", () => {
    loadOverview();
    showToast("Đã làm mới dữ liệu tổng quan", "info");
  });
}

function renderReportTable(rows) {
  const container = $("reportTableBox");
  if (!container) return;
  if (!rows || !rows.length) {
    container.innerHTML = `<div class="empty-state">Chưa có dữ liệu thống kê từ aggregation pipeline. Chạy demo để sinh dữ liệu.</div>`;
    return;
  }
  container.innerHTML = `
    <table>
      <thead>
        <tr>
          <th>Mô hình (Model)</th>
          <th class="n">Lượt gọi</th>
          <th class="n">Tổng chi phí</th>
          <th class="n">P50 Latency</th>
          <th class="n">P95 Latency</th>
          <th class="n">P99 Latency</th>
          <th class="n">P50 TTFT</th>
        </tr>
      </thead>
      <tbody>
        ${rows
          .map(
            (r) => `
          <tr>
            <td class="mono font-semibold">${r.model || "default"}</td>
            <td class="n num">${(r.total_calls || 0).toLocaleString()}</td>
            <td class="n num font-semibold text-emerald">$${fmt$(r.total_cost_usd)}</td>
            <td class="n num">${r.latency_p50_ms != null ? r.latency_p50_ms + " ms" : "-"}</td>
            <td class="n num">${r.latency_p95_ms != null ? r.latency_p95_ms + " ms" : "-"}</td>
            <td class="n num">${r.latency_p99_ms != null ? r.latency_p99_ms + " ms" : "-"}</td>
            <td class="n num">${r.ttft_p50_ms != null ? r.ttft_p50_ms + " ms" : "-"}</td>
          </tr>`
          )
          .join("")}
      </tbody>
    </table>`;
}

function renderCharts(rep, overviewData) {
  if (!rep) return;
  overviewData = overviewData || window._overviewData || {};
  const isDark = document.documentElement.dataset.theme === "dark";
  const textColor = isDark ? "#cbd5e1" : "#475569";
  const gridColor = isDark ? "#27272a" : "#f1f5f9";
  const tok = overviewData.token_economics || {};
  const workload = overviewData.workload || [];

  // Kiểm tra Chart.js đã được tải chưa
  if (typeof Chart === "undefined") {
    const latFall = $("tableLatencyFallback");
    const costFall = $("tableCostFallback");
    if (latFall) {
      latFall.style.display = "block";
      latFall.innerHTML = `<table><thead><tr><th>Model</th><th>P50</th><th>P95</th><th>P99</th></tr></thead><tbody>` +
        rep.map((r) => `<tr><td class="mono">${r.model}</td><td>${r.latency_p50_ms}ms</td><td>${r.latency_p95_ms}ms</td><td>${r.latency_p99_ms}ms</td></tr>`).join("") + `</tbody></table>`;
    }
    if (costFall) {
      costFall.style.display = "block";
      costFall.innerHTML = `<table><thead><tr><th>Model</th><th>Chi phí</th><th>Lượt gọi</th></tr></thead><tbody>` +
        rep.map((r) => `<tr><td class="mono">${r.model}</td><td>$${fmt$(r.total_cost_usd)}</td><td>${r.total_calls}</td></tr>`).join("") + `</tbody></table>`;
    }
    return;
  }

  // 1. Biểu đồ độ trễ (chartLatency)
  const ctxLat = $("chartLatency");
  if (ctxLat) {
    if (_chartLatency) _chartLatency.destroy();
    const labels = rep.map((r) => r.model || "unknown");
    _chartLatency = new Chart(ctxLat, {
      type: "bar",
      data: {
        labels: labels,
        datasets: [
          { label: "TTFT P50", data: rep.map((r) => r.ttft_p50_ms || 0), backgroundColor: "#38bdf8", borderRadius: 4 },
          { label: "Latency P50", data: rep.map((r) => r.latency_p50_ms || 0), backgroundColor: "#10b981", borderRadius: 4 },
          { label: "Latency P95", data: rep.map((r) => r.latency_p95_ms || 0), backgroundColor: "#f59e0b", borderRadius: 4 },
          { label: "Latency P99", data: rep.map((r) => r.latency_p99_ms || 0), backgroundColor: "#ef4444", borderRadius: 4 },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { labels: { color: textColor, boxWidth: 10, font: { size: 10.5 } } },
          tooltip: {
            callbacks: {
              label: (ctx) => `${ctx.dataset.label}: ${Number(ctx.raw).toLocaleString()} ms (${(Number(ctx.raw) / 1000).toFixed(2)}s)`,
            },
          },
        },
        scales: {
          x: {
            ticks: {
              color: textColor,
              font: { size: 10.5 },
              callback: function (val, index) {
                const raw = labels[index] || "";
                return raw.length > 25 ? raw.split("/").pop() : raw;
              },
            },
            grid: { display: false },
          },
          y: {
            ticks: {
              color: textColor,
              font: { size: 10.5 },
              callback: (val) => (val >= 1000 ? (val / 1000).toFixed(1) + "s" : val + "ms"),
            },
            grid: { color: gridColor },
          },
        },
      },
    });
  }

  // 2. Biểu đồ vành khuyên thành phần token (chartTokens)
  const ctxTok = $("chartTokens");
  if (ctxTok) {
    if (_chartTokens) _chartTokens.destroy();
    const tokLabels = ["Cache Read Hit", "Uncached Input", "Output Tokens", "Reasoning"];
    const tokData = [
      tok.cache_read_tokens || 0,
      tok.uncached_tokens || 0,
      tok.output_tokens || 0,
      tok.reasoning_tokens || 0,
    ];
    _chartTokens = new Chart(ctxTok, {
      type: "doughnut",
      data: {
        labels: tokLabels,
        datasets: [
          {
            data: tokData,
            backgroundColor: ["#10b981", "#3b82f6", "#8b5cf6", "#64748b"],
            borderWidth: 0,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        cutout: "62%",
        plugins: {
          legend: { position: "bottom", labels: { color: textColor, boxWidth: 10, font: { size: 10.5 } } },
          tooltip: {
            callbacks: {
              label: (ctx) => {
                const total = tokData.reduce((a, b) => a + b, 0) || 1;
                const pct = ((ctx.raw / total) * 100).toFixed(1);
                return `${ctx.label}: ${Number(ctx.raw).toLocaleString()} tokens (${pct}%)`;
              },
            },
          },
        },
      },
    });
  }

  // 3. Biểu đồ phân bố tải agent (chartWorkload)
  const ctxWorkload = $("chartWorkload");
  if (ctxWorkload) {
    if (_chartWorkload) _chartWorkload.destroy();
    const wlLabels = workload.map((w) => `${w._id || "SPAN"}`);
    const wlData = workload.map((w) => w.count || 0);
    _chartWorkload = new Chart(ctxWorkload, {
      type: "doughnut",
      data: {
        labels: wlLabels,
        datasets: [
          {
            data: wlData,
            backgroundColor: ["#f59e0b", "#8b5cf6", "#3b82f6", "#10b981"],
            borderWidth: 0,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        cutout: "62%",
        plugins: {
          legend: { position: "bottom", labels: { color: textColor, boxWidth: 10, font: { size: 10.5 } } },
          tooltip: {
            callbacks: {
              label: (ctx) => {
                const total = wlData.reduce((a, b) => a + b, 0) || 1;
                const pct = ((ctx.raw / total) * 100).toFixed(1);
                return `${ctx.label}: ${ctx.raw} lượt gọi (${pct}%)`;
              },
            },
          },
        },
      },
    });
  }

  // 4. Biểu đồ phân bố chi phí (chartCost)
  const ctxCost = $("chartCost");
  if (ctxCost) {
    if (_chartCost) _chartCost.destroy();
    const labels = rep.map((r) => r.model || "unknown");
    _chartCost = new Chart(ctxCost, {
      type: "bar",
      data: {
        labels: labels,
        datasets: [
          { label: "Chi phí ($ USD)", data: rep.map((r) => r.total_cost_usd || 0), backgroundColor: "#10b981", yAxisID: "y", borderRadius: 4 },
          { label: "Số cuộc gọi", data: rep.map((r) => r.total_calls || 0), backgroundColor: "#8b5cf6", yAxisID: "y1", borderRadius: 4 },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { labels: { color: textColor, boxWidth: 10, font: { size: 10.5 } } },
          tooltip: {
            callbacks: {
              label: (ctx) => {
                if (ctx.datasetIndex === 0) return `Chi phí: $${Number(ctx.raw).toFixed(5)} USD`;
                return `Lượt gọi: ${Number(ctx.raw).toLocaleString()} cuộc gọi`;
              },
            },
          },
        },
        scales: {
          x: {
            ticks: {
              color: textColor,
              font: { size: 10.5 },
              callback: function (val, index) {
                const raw = labels[index] || "";
                return raw.length > 25 ? raw.split("/").pop() : raw;
              },
            },
            grid: { display: false },
          },
          y: {
            type: "linear",
            position: "left",
            ticks: {
              color: textColor,
              font: { size: 10.5 },
              callback: (val) => "$" + Number(val).toFixed(4),
            },
            grid: { color: gridColor },
          },
          y1: {
            type: "linear",
            position: "right",
            ticks: {
              color: textColor,
              font: { size: 10.5 },
              callback: (val) => val.toLocaleString() + " calls",
            },
            grid: { display: false },
          },
        },
      },
    });
  }
}

// --- Trace và biểu đồ Gantt Waterfall ---
async function loadTraces() {
  const p = new URLSearchParams({
    workspace: $("fWorkspace").value.trim(),
    tag: $("fTag").value.trim(),
    status: $("fStatus").value,
    limit: 50,
  });

  $("traceBox").innerHTML = `<div class="loading-state">Đang tải danh sách traces…</div>`;

  try {
    const rows = await (await fetch("/api/traces?" + p)).json();
    if (!rows.length) {
      $("traceBox").innerHTML = `<div class="empty-state">Không có trace nào khớp với điều kiện lọc.</div>`;
      return;
    }

    $("traceBox").innerHTML = `
      <table>
        <thead>
          <tr>
            <th>Trace ID</th>
            <th>Workspace</th>
            <th>Thẻ (Tags)</th>
            <th class="n">Thời lượng</th>
            <th class="n">Chi phí</th>
            <th>Trạng thái</th>
            <th>Ảo giác</th>
            <th>Bắt đầu</th>
          </tr>
        </thead>
        <tbody>
          ${rows
            .map(
              (t) => `
            <tr data-trace="${t._id}">
              <td class="mono font-semibold" style="color:var(--primary);">${t._id}</td>
              <td class="mono">${t.workspace_id || "-"}</td>
              <td>${(t.tags || []).map((tag) => `<span class="badge badge-neutral">${tag}</span>`).join(" ")}</td>
              <td class="n num">${t.duration_ms != null ? t.duration_ms + " ms" : "-"}</td>
              <td class="n num font-semibold text-emerald">$${fmt$(t.total_cost_usd)}</td>
              <td>${statusPill(t.status)}</td>
              <td>${flagPill(t.has_hallucination)}</td>
              <td>${fmtT(t.start_time)}</td>
            </tr>`
            )
            .join("")}
        </tbody>
      </table>`;

    document.querySelectorAll("#traceBox tr[data-trace]").forEach((r) =>
      r.addEventListener("click", () => openTrace(r.dataset.trace))
    );
    refreshIcons();
  } catch (err) {
    showToast("Lỗi tải traces: " + err.message, "error");
  }
}

$("fGo").addEventListener("click", loadTraces);
$("fReset").addEventListener("click", () => {
  $("fWorkspace").value = "";
  $("fTag").value = "";
  $("fStatus").value = "";
  loadTraces();
});

// --- Trình xem Gantt Waterfall và bảng chi tiết ---
let _currentTrace = null;
let _currentSpans = [];
let _activeSpan = null;
let _currentTab = "io";

async function openTrace(id, targetSpanId = null, targetTab = null) {
  const ov = $("waterfallOverlay");
  if (!ov) return;
  ov.style.display = "flex";

  $("wfTree").innerHTML = `<div class="loading-state">Đang nạp dữ liệu Waterfall cho ${escapeHtml(id)}…</div>`;
  $("inspectorBody").innerHTML = `<div class="empty-inspector"><span>Đang nạp thông tin span…</span></div>`;

  try {
    const d = await (await fetch("/api/trace/" + encodeURIComponent(id))).json();
    if (d.error) {
      showToast("Lỗi nạp trace: " + d.error, "error");
      ov.style.display = "none";
      return;
    }
    _currentTrace = d.trace;
    _currentSpans = d.spans || [];
    if (targetTab) {
      _currentTab = targetTab;
      document.querySelectorAll("#inspectorTabs .tab-btn").forEach((x) => {
        x.classList.toggle("active", x.dataset.tab === targetTab);
      });
    }
    renderWaterfall(_currentTrace, _currentSpans, targetSpanId);
    history.replaceState(null, null, `#trace/${encodeURIComponent(id)}`);
  } catch (err) {
    showToast("Lỗi tải trace: " + err.message, "error");
    ov.style.display = "none";
  }
}

function closeWaterfall() {
  const ov = $("waterfallOverlay");
  if (ov) ov.style.display = "none";
  _currentTrace = null;
  _currentSpans = [];
  _activeSpan = null;
  history.replaceState(null, null, "#traces");
}

$("btnCloseWaterfall").addEventListener("click", closeWaterfall);
$("btnCopyTraceId").addEventListener("click", () => {
  if (_currentTrace && _currentTrace._id) {
    navigator.clipboard.writeText(_currentTrace._id);
    showToast("Đã sao chép Trace ID: " + _currentTrace._id, "success");
  }
});

// Điều hướng các tab chi tiết
$("inspectorTabs").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b || !b.dataset.tab) return;
  document.querySelectorAll("#inspectorTabs .tab-btn").forEach((x) => x.classList.remove("active"));
  b.classList.add("active");
  _currentTab = b.dataset.tab;
  if (_activeSpan) renderInspectorTab(_activeSpan, _currentTab);
});

let _wfScale = "smart";

function setupWaterfallScaleControls() {
  const modeContainer = $("wfScaleMode");
  if (!modeContainer) return;
  modeContainer.addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b || !b.dataset.scale) return;
    _wfScale = b.dataset.scale;
    document.querySelectorAll("#wfScaleMode .segment-btn").forEach((x) => x.classList.remove("active"));
    b.classList.add("active");
    if (_currentTrace && _currentSpans) {
      renderWaterfall(_currentTrace, _currentSpans);
    }
  });
}
setupWaterfallScaleControls();

function renderWaterfall(trace, spans, targetSpanId = null) {
  $("wfTraceId").textContent = trace._id;
  $("wfStatusBadge").textContent = (trace.status || "OK").toUpperCase();
  $("wfStatusBadge").className = `badge ${trace.status === "success" || trace.status === "OK" ? "badge-success" : "badge-danger"}`;
  $("wfWorkspace").textContent = trace.workspace_id || "-";
  const durMs = trace.duration_ms || 0;
  $("wfDuration").textContent = durMs >= 1000 ? `${(durMs / 1000).toFixed(2)}s (${durMs} ms)` : `${durMs} ms`;
  $("wfCost").textContent = "$" + fmt$(trace.total_cost_usd);
  $("wfSpanCount").textContent = spans.length;

  if ($("wfHalBadge")) {
    $("wfHalBadge").style.display = trace.has_hallucination ? "inline-flex" : "none";
  }

  const totalDur = Math.max(1, trace.duration_ms || 1);
  const traceStart = new Date(trace.start_time).getTime();
  const totalExecutionDur = Math.max(1, spans.reduce((acc, s) => acc + (s.duration_ms || 0), 0));

  // Đồng bộ các nút chuyển thang đo
  document.querySelectorAll("#wfScaleMode .segment-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.scale === _wfScale);
  });

  // Cập nhật thước đo
  if (_wfScale === "smart") {
    $("wfRulerMid").textContent = "Active: " + (totalExecutionDur / 1000).toFixed(1) + "s";
    $("wfRulerEnd").textContent = "Phiên: " + (totalDur / 1000).toFixed(1) + "s";
  } else {
    $("wfRulerMid").textContent = Math.round(totalDur / 2).toLocaleString() + " ms";
    $("wfRulerEnd").textContent = totalDur.toLocaleString() + " ms";
  }

  // Tạo các hàng trong cây
  let runningExecOffset = 0;

  $("wfTree").innerHTML = spans
    .map((s, idx) => {
      const spanStart = new Date(s.start_time).getTime();
      const offsetMs = Math.max(0, spanStart - traceStart);
      const spanDur = s.duration_ms || 0;

      let leftPct = 0;
      let widthPct = 0;

      if (_wfScale === "smart") {
        // Thang thông minh: phân bố span theo thời gian chạy, thanh rộng tối thiểu 4%
        const durShare = spanDur / totalExecutionDur;
        leftPct = Math.min(94, (runningExecOffset / totalExecutionDur) * 88);
        widthPct = Math.max(4.0, Math.min(100 - leftPct, durShare * 88));
        runningExecOffset += spanDur;
      } else {
        // Thang thực: thời gian chính xác 100%
        leftPct = Math.min(96, (offsetMs / totalDur) * 100);
        widthPct = Math.max(1.5, Math.min(100 - leftPct, (spanDur / totalDur) * 100));
      }

      const kindClass = (s.span_kind || "span").toLowerCase();
      const depthIndent = (s._depth || 0) * 14;
      const hasHal = s.evaluations && s.evaluations.hallucination && s.evaluations.hallucination.flag;
      const durText = spanDur >= 1000 ? (spanDur / 1000).toFixed(2) + "s" : spanDur + "ms";

      return `
      <div class="wf-span-row" data-span-id="${s._id}" data-idx="${idx}">
        <span class="wf-span-idx">#${idx + 1}</span>
        <div class="wf-span-info" style="padding-left: ${depthIndent}px;">
          ${kindPill(s.span_kind)}
          <span class="wf-span-name" title="${escapeHtml(s.name || s._id)}">${escapeHtml(s.span_kind === "TOOL" && s.name && s.name !== s.operation_name ? `${s.operation_name} (${s.name})` : s.operation_name || s.name || s._id)}</span>
          ${hasHal ? '<span class="badge badge-danger" title="Phát hiện ảo giác">⚑</span>' : ""}
        </div>
        <div class="wf-gantt-track">
          <div class="wf-gantt-bar ${kindClass}" style="left:${leftPct.toFixed(2)}%; width:${widthPct.toFixed(2)}%;" title="Offset: ${offsetMs}ms · Duration: ${spanDur}ms">
            ${widthPct > 6 ? `<span style="font-size:9.5px; opacity:0.95;">${durText}</span>` : ""}
          </div>
        </div>
        <div class="wf-span-metrics">
          <span class="num">${durText}</span>
          <span class="num text-emerald" style="margin-left:6px;">${s.cost_usd != null ? "$" + fmt$(s.cost_usd) : ""}</span>
        </div>
      </div>`;
    })
    .join("");

  document.querySelectorAll(".wf-span-row").forEach((row) => {
    row.addEventListener("click", () => {
      document.querySelectorAll(".wf-span-row").forEach((r) => r.classList.remove("active"));
      row.classList.add("active");
      const span = spans[Number(row.dataset.idx)];
      _activeSpan = span;
      renderInspectorTab(span, _currentTab);
    });
  });

  // Chọn targetSpanId nếu có, nếu không chọn span LLM đầu tiên có nội dung hoặc span đầu tiên
  if (spans.length > 0) {
    let targetIdx = 0;
    if (targetSpanId) {
      const foundIdx = spans.findIndex((s) => s._id === targetSpanId);
      if (foundIdx >= 0) targetIdx = foundIdx;
    } else {
      const llmWithTextIdx = spans.findIndex(
        (s) => s.span_kind === "LLM" && s.io && s.io.output && String(s.io.output.content || "").trim().length > 0
      );
      if (llmWithTextIdx >= 0) targetIdx = llmWithTextIdx;
    }
    const firstRow = document.querySelector(`.wf-span-row[data-idx="${targetIdx}"]`);
    if (firstRow) firstRow.click();
  }

  refreshIcons();
}

function renderInspectorTab(span, tab) {
  const container = $("inspectorBody");
  if (!container || !span) return;

  if (tab === "io") {
    container.innerHTML = renderIoChat(span);
    const copyBtn = $("btnCopySpanId");
    if (copyBtn) {
      copyBtn.addEventListener("click", () => {
        navigator.clipboard.writeText(span._id);
        showToast("Đã sao chép Span ID: " + span._id, "success");
      });
    }
  } else if (tab === "cost") {
    const tokens = span.usage || span.token_counts || {};
    const input = tokens.input_tokens ?? tokens.input ?? 0;
    const cacheRead = tokens.cache_read_tokens ?? tokens.cache_read ?? 0;
    const cacheWrite = tokens.cache_write_tokens ?? tokens.cache_write ?? 0;
    const output = tokens.output_tokens ?? tokens.output ?? 0;
    const reasoning = tokens.reasoning_tokens ?? tokens.reasoning ?? 0;
    const uncached = Math.max(0, input - cacheRead);

    // Tìm quy tắc giá phù hợp theo pricing_id hoặc model
    const model = span.model_config ? span.model_config.response_model || span.model_config.request_model || "" : "";
    let matchedRule = null;
    if (_pricingRows && _pricingRows.length) {
      if (span.pricing_id) {
        matchedRule = _pricingRows.find((r) => r._id === span.pricing_id);
      }
      if (!matchedRule && model) {
        matchedRule = _pricingRows.find((r) => {
          try {
            return new RegExp(r.model_pattern).test(model);
          } catch {
            return false;
          }
        });
      }
    }

    const rates = matchedRule ? matchedRule.rates : null;
    const rUncached = rates ? rates.uncached_input : "R_uncached";
    const rCache = rates ? rates.cache_read_input : "R_cache";
    const rOutput = rates ? rates.standard_output : "R_output";

    const costUncached = rates ? ((uncached * rates.uncached_input) / 1e6).toFixed(5) : null;
    const costCache = rates ? ((cacheRead * rates.cache_read_input) / 1e6).toFixed(5) : null;
    const costOutput = rates ? ((output * rates.standard_output) / 1e6).toFixed(5) : null;

    container.innerHTML = `
      <div class="inspector-section">
        <div class="inspector-title">Tổng Chi phí Span (Span Cost)</div>
        <div style="font-size:26px; font-weight:700;" class="num text-emerald">$${fmt$(span.cost_usd)} USD</div>
        <div style="font-size:12px; color:var(--muted); margin-top:4px;">Tính theo công thức cache-aware OTel GenAI (Non-double-counting)</div>
      </div>

      <div class="inspector-section">
        <div class="inspector-title">Phân tích Phân bổ Tokens</div>
        <table class="token-breakdown-table">
          <thead>
            <tr>
              <th>Loại Token</th>
              <th class="n">Số lượng</th>
              <th class="n">Ghi chú</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>Input Không Cache (T_uncached)</td>
              <td class="n num font-semibold">${uncached.toLocaleString()}</td>
              <td class="n">input - cache_read</td>
            </tr>
            <tr>
              <td>Cache Đọc (Cache Hit)</td>
              <td class="n num text-emerald font-semibold">${cacheRead.toLocaleString()}</td>
              <td class="n">Được giảm giá 50%</td>
            </tr>
            <tr>
              <td>Cache Ghi (Cache Write)</td>
              <td class="n num">${cacheWrite.toLocaleString()}</td>
              <td class="n">-</td>
            </tr>
            <tr>
              <td>Output Chuẩn (Standard Output)</td>
              <td class="n num font-semibold">${output.toLocaleString()}</td>
              <td class="n">-</td>
            </tr>
            <tr>
              <td>Reasoning Tokens</td>
              <td class="n num">${reasoning.toLocaleString()}</td>
              <td class="n">-</td>
            </tr>
          </tbody>
        </table>
      </div>

      <div class="inspector-section">
        <div class="inspector-title">Công thức Áp dụng (Mathematical Model)</div>
        <div class="math-formula-card">
          <div class="math-expr-wrap">
            <div class="math-expr">
              <span class="math-var">C<sub>span</sub></span>
              <span class="math-eq">=</span>
              <div class="math-fraction">
                <div class="math-num">
                  <span class="math-group">(<span class="math-term uncached">${uncached.toLocaleString()} &times; $${rUncached}</span>)</span>
                  <span class="math-op">+</span>
                  <span class="math-group">(<span class="math-term cached">${cacheRead.toLocaleString()} &times; $${rCache}</span>)</span>
                  <span class="math-op">+</span>
                  <span class="math-group">(<span class="math-term output">${output.toLocaleString()} &times; $${rOutput}</span>)</span>
                </div>
                <div class="math-den">1,000,000 (Quy đổi 1M Tokens)</div>
              </div>
              <span class="math-eq">=</span>
              <span class="math-var" style="font-size:16px;">$${fmt$(span.cost_usd)}</span>
            </div>
          </div>

          <div class="math-steps">
            <div class="math-step-row">
              <div class="math-step-label">
                <span class="badge badge-chain">T_uncached</span>
                <span>${input.toLocaleString()} (Input) - ${cacheRead.toLocaleString()} (Cache) = <b>${uncached.toLocaleString()}</b> tokens</span>
              </div>
              <span class="math-step-val">${costUncached ? `$${costUncached}` : `${uncached.toLocaleString()} t`}</span>
            </div>
            <div class="math-step-row">
              <div class="math-step-label">
                <span class="badge badge-success">Cache_read</span>
                <span><b>${cacheRead.toLocaleString()}</b> tokens đọc từ đệm (được giảm 50% đơn giá)</span>
              </div>
              <span class="math-step-val text-emerald">${costCache ? `$${costCache}` : `${cacheRead.toLocaleString()} t`}</span>
            </div>
            <div class="math-step-row">
              <div class="math-step-label">
                <span class="badge badge-llm">Standard Output</span>
                <span><b>${output.toLocaleString()}</b> tokens sinh ra</span>
              </div>
              <span class="math-step-val">${costOutput ? `$${costOutput}` : `${output.toLocaleString()} t`}</span>
            </div>
            ${
              reasoning > 0
                ? `
            <div class="math-step-row">
              <div class="math-step-label">
                <span class="badge badge-neutral">Reasoning</span>
                <span><b>${reasoning.toLocaleString()}</b> reasoning tokens</span>
              </div>
              <span class="math-step-val">${reasoning.toLocaleString()} t</span>
            </div>`
                : ""
            }
          </div>
        </div>
      </div>
    `;
  } else if (tab === "quality") {
    const ev = span.evaluations || {};
    const hal = ev.hallucination || {};
    const rv = ev.reviewed || {};
    const score = hal.score != null ? hal.score : 0;
    const scorePct = Math.round(score * 100);
    const scoreColor = score >= 0.7 ? "var(--danger)" : score >= 0.3 ? "var(--warn)" : "var(--ok)";

    container.innerHTML = `
      <div class="inspector-section">
        <div class="inspector-title">Đánh giá Ảo giác (Hallucination Detection)</div>
        <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:6px;">
          <span>Điểm số Ảo giác (Score):</span>
          <b class="num" style="font-size:18px; color:${scoreColor};">${score.toFixed(3)} (${scorePct}%)</b>
        </div>
        <div class="progress-bar"><div class="progress-fill" style="width:${scorePct}%; background:${scoreColor};"></div></div>
        <div style="margin-top:8px;">
          Trạng thái cờ: ${hal.flag ? pill("CÓ ẢO GIÁC (FLAGGED)", "danger") : pill("BÌNH THƯỜNG", "success")}
        </div>
      </div>

      <div class="inspector-section">
        <div class="inspector-title">Giải trình của LLM-Judge (Judge Rationale)</div>
        <div class="message-bubble">${escapeHtml(ev.judge_rationale || "Chưa có nhận xét từ judge mô hình.")}</div>
      </div>

      <div class="inspector-section">
        <div class="inspector-title">Thẩm định của Con người (Human Review)</div>
        <p style="font-size:12.5px; color:var(--muted); margin-bottom:10px;">
          Trạng thái hiện tại: <b>${rv.verdict ? (rv.verdict === "confirmed" ? "ĐÃ XÁC NHẬN" : "ĐÃ BÁC BỎ") : "CHƯA DUYỆT"}</b>
          ${rv.reviewed_at ? ` · lúc ${fmtT(rv.reviewed_at)}` : ""}
        </p>
        <div style="display:flex; gap:10px;">
          <button class="btn btn-primary btn-sm" id="btnConfirmHal">Xác nhận Ảo giác (Đúng)</button>
          <button class="btn btn-outline btn-sm" id="btnDismissHal">Bác bỏ (Sai - False Positive)</button>
        </div>
      </div>
    `;

    $("btnConfirmHal").addEventListener("click", () => reviewSpan(span._id, "confirmed"));
    $("btnDismissHal").addEventListener("click", () => reviewSpan(span._id, "dismissed"));
  } else if (tab === "json") {
    container.innerHTML = `
      <div class="inspector-section">
        <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:8px;">
          <div class="inspector-title" style="margin:0;">Raw Span Document</div>
          <button class="btn btn-outline btn-sm" id="btnCopySpanJson">Copy JSON</button>
        </div>
        <pre class="mono message-bubble" style="max-height:420px; overflow-y:auto;">${escapeHtml(JSON.stringify(span, null, 2))}</pre>
      </div>
    `;
    $("btnCopySpanJson").addEventListener("click", () => {
      navigator.clipboard.writeText(JSON.stringify(span, null, 2));
      showToast("Đã sao chép Span JSON vào clipboard", "success");
    });
  }

  refreshIcons();
}

function renderIoChat(span) {
  let html = `
    <div class="inspector-section">
      <div class="inspector-title" style="display:flex; justify-content:space-between; align-items:center;">
        <span>Span ID: <span class="mono" style="color:var(--primary); font-weight:700;">${span._id}</span></span>
        <button class="btn btn-outline btn-sm" id="btnCopySpanId" title="Copy Span ID">
          <i data-lucide="copy" class="btn-icon"></i>
          <span>Copy ID</span>
        </button>
      </div>
      <div style="display:flex; gap:8px; margin-top:8px; flex-wrap:wrap;">
        ${kindPill(span.span_kind)}
        <span class="badge badge-neutral mono font-semibold">${span.model_config ? span.model_config.response_model || span.model_config.request_model || "model" : "default"}</span>
        <span class="badge badge-neutral">${span.duration_ms != null ? (span.duration_ms >= 1000 ? (span.duration_ms / 1000).toFixed(2) + "s" : span.duration_ms + " ms") : "-"}</span>
        ${span.cost_usd != null ? `<span class="badge badge-success font-semibold">$${fmt$(span.cost_usd)}</span>` : ""}
      </div>
    </div>
  `;

  html += `<div class="chat-thread">`;

  // 1. Phân tích và hiển thị các thông điệp đầu vào
  const inp = span.io?.input;
  if (inp) {
    if (Array.isArray(inp.messages)) {
      inp.messages.forEach((m, i) => {
        const role = m.role || "user";
        const content = typeof m.content === "string" ? m.content : JSON.stringify(m.content, null, 2);
        const icon = role === "user" ? "user" : role === "system" ? "settings" : role === "assistant" ? "bot" : "wrench";
        const roleLabel = role === "user" ? "Người dùng (User Prompt)" : role === "system" ? "System Prompt" : role === "assistant" ? "Trợ lý (Assistant)" : "Công cụ (Tool)";

        html += `
          <div class="chat-msg ${role}">
            <div class="chat-msg-header">
              <div class="chat-msg-author">
                <i data-lucide="${icon}"></i>
                <span>${roleLabel}</span>
              </div>
              <span class="mono" style="font-size:11px; color:var(--muted);">Tin nhắn #${i + 1}</span>
            </div>
            <div class="chat-msg-body">${formatMessageText(content)}</div>
          </div>
        `;
      });
    } else if (span.span_kind === "TOOL") {
      html += `
        <div class="chat-msg tool">
          <div class="chat-msg-header">
            <div class="chat-msg-author">
              <i data-lucide="wrench"></i>
              <span>Tham số đầu vào Công cụ (Tool Arguments)</span>
            </div>
          </div>
          <div class="chat-msg-body">
            <pre><code>${escapeHtml(typeof inp === "string" ? inp : JSON.stringify(inp, null, 2))}</code></pre>
          </div>
        </div>
      `;
    } else {
      const txt = typeof inp === "string" ? inp : inp.prompt || JSON.stringify(inp, null, 2);
      html += `
        <div class="chat-msg user">
          <div class="chat-msg-header">
            <div class="chat-msg-author">
              <i data-lucide="user"></i>
              <span>Đầu vào (Input Context)</span>
            </div>
          </div>
          <div class="chat-msg-body">${formatMessageText(txt)}</div>
        </div>
      `;
    }
  }

  // 2. Phân tích và hiển thị đầu ra
  const out = span.io?.output;
  if (out) {
    let outText = "";
    let toolCalls = [];

    if (typeof out === "string") {
      outText = out;
    } else if (out && typeof out === "object") {
      outText = out.content || "";
      if (Array.isArray(out.tool_calls)) {
        toolCalls = out.tool_calls;
      }
      if (!outText && !toolCalls.length && out.result != null) {
        outText = typeof out.result === "string" ? out.result : JSON.stringify(out.result, null, 2);
      }
      if (!outText && !toolCalls.length) {
        outText = JSON.stringify(out, null, 2);
      }
    }

    if (span.span_kind === "TOOL") {
      html += `
        <div class="chat-msg assistant">
          <div class="chat-msg-header">
            <div class="chat-msg-author">
              <i data-lucide="check-circle-2"></i>
              <span>Kết quả Thực thi Công cụ (Tool Execution Result)</span>
            </div>
          </div>
          <div class="chat-msg-body">
            <pre><code>${escapeHtml(outText)}</code></pre>
          </div>
        </div>
      `;
    } else {
      html += `
        <div class="chat-msg assistant">
          <div class="chat-msg-header">
            <div class="chat-msg-author">
              <i data-lucide="bot"></i>
              <span>Phản hồi Mô hình (Model Response)</span>
            </div>
            ${span.model_config?.response_model ? `<span class="badge badge-neutral mono">${span.model_config.response_model}</span>` : ""}
          </div>
          <div class="chat-msg-body">
            ${outText ? formatMessageText(outText) : '<em style="color:var(--muted);">Không có nội dung văn bản</em>'}

            ${toolCalls
              .map((tc) => {
                const isStr = typeof tc === "string";
                const fn = isStr ? { name: tc } : tc.function || tc || {};
                const toolName = fn.name || tc.name || (isStr ? tc : "tool");
                let rawArgs = fn.arguments !== undefined ? fn.arguments : tc.arguments;
                if (rawArgs === undefined && Array.isArray(_currentSpans)) {
                  const childTool = _currentSpans.find(
                    (s) => s.parent_span_id === span._id && s.span_kind === "TOOL" && (s.name === toolName || !toolName)
                  );
                  if (childTool && childTool.io && childTool.io.input) {
                    rawArgs = childTool.io.input.arguments ?? childTool.io.input;
                  }
                }
                const args =
                  rawArgs === undefined || rawArgs === null
                    ? ""
                    : typeof rawArgs === "string"
                      ? rawArgs
                      : JSON.stringify(rawArgs, null, 2);
                return `
                <div class="tool-call-card">
                  <div class="tool-call-title">
                    <i data-lucide="terminal"></i>
                    <span>Gọi công cụ: <b>${escapeHtml(toolName)}</b></span>
                  </div>
                  ${args ? `<div class="tool-call-args">${escapeHtml(args)}</div>` : ""}
                </div>
              `;
              })
              .join("")}
          </div>
        </div>
      `;
    }
  }

  html += `</div>`;
  return html;
}

function formatMessageText(text) {
  if (!text) return "";
  let clean = text;
  if (clean.includes("\\n") && !clean.includes("\n")) {
    try {
      clean = clean.replace(/\\n/g, "\n");
    } catch {}
  }
  const escaped = escapeHtml(clean);
  return escaped.replace(/```([a-z0-9_-]*)\n([\s\S]*?)```/gi, (match, lang, code) => {
    return `<pre><code class="language-${lang}">${code}</code></pre>`;
  });
}

function refreshIcons() {
  if (typeof lucide !== "undefined" && lucide.createIcons) {
    try {
      lucide.createIcons();
    } catch {}
  }
}

function escapeHtml(str) {
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

// --- Hàng đợi rà soát ảo giác ---
let _halFilter = "all";

async function loadHal() {
  $("halBox").innerHTML = `<div class="loading-state">Đang tải hàng đợi ảo giác…</div>`;
  try {
    const rows = await (await fetch("/api/hallucinations?limit=50")).json();

    const filtered = rows.filter((s) => {
      const rv = (s.evaluations && s.evaluations.reviewed && s.evaluations.reviewed.verdict) || null;
      if (_halFilter === "pending") return rv == null;
      if (_halFilter === "confirmed") return rv === "confirmed";
      if (_halFilter === "dismissed") return rv === "dismissed";
      return true;
    });

    if ($("halBadge")) {
      const pendingCount = rows.filter((s) => !s.evaluations?.reviewed?.verdict).length;
      $("halBadge").textContent = pendingCount;
      $("halBadge").style.display = pendingCount > 0 ? "inline-block" : "none";
    }

    if (!filtered.length) {
      $("halBox").innerHTML = `<div class="empty-state">Không có span nào trong danh mục "${_halFilter}".</div>`;
      return;
    }

    $("halBox").innerHTML = `
      <table>
        <thead>
          <tr>
            <th>Span ID &amp; Trích đoạn Output</th>
            <th class="n">Điểm Ảo giác</th>
            <th>Giải trình Judge</th>
            <th>Trạng thái Review</th>
            <th class="n">Thao tác</th>
          </tr>
        </thead>
        <tbody>
          ${filtered
            .map((s) => {
              const h = (s.evaluations && s.evaluations.hallucination) || {};
              const rv = (s.evaluations && s.evaluations.reviewed) || {};
              const snippet = s.io && s.io.output ? (typeof s.io.output === "string" ? s.io.output : s.io.output.content || "") : "";
              const rationale = s.evaluations && s.evaluations.judge_rationale ? s.evaluations.judge_rationale : "-";

              return `
              <tr>
                <td>
                  <a href="#" class="mono font-semibold" style="color:var(--primary);" data-open-trace="${s.trace_id}" data-open-span="${s._id}">${s._id}</a>
                  <div style="font-size:12px; color:var(--muted); margin-top:4px; max-width:320px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;">
                    ${escapeHtml(snippet.slice(0, 80))}…
                  </div>
                </td>
                <td class="n num font-semibold" style="color:${(h.score || 0) >= 0.7 ? "var(--danger)" : "var(--warn)"};">${(h.score || 0).toFixed(3)}</td>
                <td style="max-width:280px; font-size:12px; color:var(--ink-secondary); line-height:1.4;">${escapeHtml(rationale.slice(0, 110))}…</td>
                <td>${rv.verdict ? (rv.verdict === "confirmed" ? pill("XÁC NHẬN", "danger") : pill("BÁC BỎ", "success")) : pill("CHỜ DUYỆT", "warning")}</td>
                <td class="n">
                  <div style="display:flex; justify-content:flex-end; gap:6px;">
                    <button class="btn btn-outline btn-sm" data-confirm-id="${s._id}" title="Xác nhận đúng ảo giác">Đúng</button>
                    <button class="btn btn-outline btn-sm" data-dismiss-id="${s._id}" title="Bác bỏ (False Positive)">Sai</button>
                  </div>
                </td>
              </tr>`;
            })
            .join("")}
        </tbody>
      </table>`;

    document.querySelectorAll("#halBox [data-open-trace]").forEach((a) =>
      a.addEventListener("click", (e) => {
        e.preventDefault();
        openTrace(a.dataset.openTrace, a.dataset.openSpan || null, "quality");
      })
    );

    document.querySelectorAll("#halBox [data-confirm-id]").forEach((btn) =>
      btn.addEventListener("click", () => reviewSpan(btn.dataset.confirmId, "confirmed"))
    );

    document.querySelectorAll("#halBox [data-dismiss-id]").forEach((btn) =>
      btn.addEventListener("click", () => reviewSpan(btn.dataset.dismissId, "dismissed"))
    );
    refreshIcons();
  } catch (err) {
    showToast("Lỗi nạp hàng đợi ảo giác: " + err.message, "error");
  }
}

// Các tab lọc ảo giác theo phân đoạn
$("halFilterTabs").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b || !b.dataset.filter) return;
  document.querySelectorAll("#halFilterTabs .segment-btn").forEach((x) => x.classList.remove("active"));
  b.classList.add("active");
  _halFilter = b.dataset.filter;
  loadHal();
});

async function reviewSpan(spanId, verdict) {
  const actionText = verdict === "confirmed" ? "Xác nhận có ảo giác" : "Bác bỏ cờ ảo giác (False positive)";
  showConfirm(
    "Xác nhận Thẩm định Ảo giác",
    `Bạn có chắc chắn muốn đánh dấu <b>${actionText}</b> cho span <span class="mono">${spanId}</span>?`,
    async () => {
      try {
        const r = await fetch("/api/review", {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-TraceLeaf-Request": "1",
          },
          body: JSON.stringify({ span_id: spanId, verdict: verdict, note: "Thao tác từ Dashboard UI" }),
        });
        const res = await r.json();
        if (!r.ok) {
          showToast("Lỗi ghi nhận thẩm định: " + (res.error || "Không rõ"), "error");
          return;
        }
        showToast(`Đã ghi nhận kết quả "${verdict}" cho ${spanId}`, "success");
        loadHal();
        if (_activeSpan && _activeSpan._id === spanId) {
          _activeSpan.evaluations = _activeSpan.evaluations || {};
          _activeSpan.evaluations.reviewed = { verdict, reviewed_at: new Date().toISOString() };
          renderInspectorTab(_activeSpan, _currentTab);
        }
      } catch (err) {
        showToast("Lỗi kết nối khi gửi thẩm định: " + err.message, "error");
      }
    }
  );
}

// --- Giới hạn ngân sách và circuit breaker ---
async function loadBudget() {
  $("budgetPage").innerHTML = `<div class="loading-state">Đang tải trạng thái ngân sách…</div>`;
  $("alertsPage").innerHTML = `<div class="loading-state">Đang tải nhật ký cảnh báo…</div>`;

  try {
    const [budgets, alerts] = await Promise.all([
      (await fetch("/api/budgets")).json(),
      (await fetch("/api/alerts?limit=50")).json(),
    ]);

    $("budgetPage").innerHTML = budgets
      .map((b) => {
        const pct = Math.min(100, (b.current_spend_usd / b.budget_limit_usd) * 100);
        const barClass = pct >= 100 ? "danger" : pct >= 80 ? "warn" : "";

        return `
        <div class="card" style="padding:18px;">
          <div style="display:flex; justify-content:space-between; align-items:center;">
            <h3 class="mono font-semibold" style="margin:0; font-size:16px;">${b.workspace_id}</h3>
            ${b.circuit_breaker_open ? pill("CIRCUIT BREAKER: NGẮT", "danger") : pill("BÌNH THƯỜNG", "success")}
          </div>

          <div style="margin:14px 0;">
            <div style="display:flex; justify-content:space-between; font-size:14px;">
              <span class="num font-semibold">$${b.current_spend_usd} / $${b.budget_limit_usd} USD</span>
              <span class="num font-semibold">${pct.toFixed(1)}%</span>
            </div>
            <div class="progress-bar"><div class="progress-fill ${barClass}" style="width:${pct}%"></div></div>
          </div>

          <div style="font-size:12.5px; color:var(--muted); margin-bottom:12px;">
            <span>Ngưỡng cảnh báo đã kích hoạt: <b>${(b.triggered || []).join(", ") || "Chưa có"}</b></span>
          </div>

          ${
            b.circuit_breaker_open
              ? `<button class="btn btn-danger btn-sm" data-reset-ws="${b.workspace_id}">
                  Mở lại Circuit Breaker
                 </button>`
              : ""
          }
        </div>`;
      })
      .join("");

    document.querySelectorAll("[data-reset-ws]").forEach((btn) => {
      btn.addEventListener("click", () => resetBreaker(btn.dataset.resetWs));
    });
    refreshIcons();

    $("alertsPage").innerHTML = `
      <table>
        <thead>
          <tr>
            <th>Mức độ</th>
            <th>Workspace</th>
            <th class="n">Tỷ lệ</th>
            <th>Thời điểm</th>
            <th>Nội dung sự kiện</th>
          </tr>
        </thead>
        <tbody>
          ${
            alerts.length
              ? alerts
                  .map(
                    (a) => `
                <tr>
                  <td>${pill(a.level, a.level === "CIRCUIT_BREAKER" ? "danger" : "warning")}</td>
                  <td class="mono font-semibold">${a.workspace_id}</td>
                  <td class="n num">${a.ratio != null ? (Number(a.ratio) * 100).toFixed(1) + "%" : "-"}</td>
                  <td>${fmtT(a.at)}</td>
                  <td>${a.message || a.reason || "-"}</td>
                </tr>`
                  )
                  .join("")
              : `<tr><td colspan="5"><div class="empty-state">Không có cảnh báo ngân sách nào.</div></td></tr>`
          }
        </tbody>
      </table>`;
  } catch (err) {
    showToast("Lỗi nạp trang ngân sách: " + err.message, "error");
  }
}

function resetBreaker(workspace) {
  showConfirm(
    "Mở lại Circuit Breaker",
    `Xác nhận mở lại mạch cho workspace <b>${workspace}</b>? Lưu ý: Đảm bảo chi phí và luồng chạy đã được kiểm soát.`,
    async () => {
      try {
        const r = await fetch("/api/breaker/reset", {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-TraceLeaf-Request": "1",
          },
          body: JSON.stringify({ workspace: workspace }),
        });
        const res = await r.json();
        if (!r.ok) {
          showToast("Lỗi reset breaker: " + res.error, "error");
          return;
        }
        showToast(`Đã mở lại Circuit Breaker cho ${workspace}`, "success");
        loadBudget();
      } catch (err) {
        showToast("Lỗi kết nối khi reset: " + err.message, "error");
      }
    }
  );
}

// --- Bảng giá và mô phỏng chi phí tương tác ---
let _pricingRows = [];

function spanCostFormula(u, r) {
  const tU = Math.max(0, (u.input || 0) - (u.cache_read || 0));
  return (
    (tU * (r.uncached_input || 0) +
      (u.cache_read || 0) * (r.cache_read_input || 0) +
      (u.cache_write || 0) * (r.cache_write_input || 0) +
      (u.output || 0) * (r.standard_output || 0) +
      (u.reasoning || 0) * (r.reasoning_output || 0)) /
    1e6
  );
}

async function loadPricing() {
  $("pricingBox").innerHTML = `<div class="loading-state">Đang tải bảng giá…</div>`;
  try {
    const rows = await (await fetch("/api/pricing")).json();
    _pricingRows = rows;

    $("pricingBox").innerHTML = `
      <table>
        <thead>
          <tr>
            <th>ID Quy tắc</th>
            <th>Provider</th>
            <th>Mẫu Model (Pattern)</th>
            <th>Hiệu lực</th>
            <th class="n">Uncached Input</th>
            <th class="n">Cache Đọc</th>
            <th class="n">Standard Output</th>
          </tr>
        </thead>
        <tbody>
          ${rows
            .map(
              (p) => `
            <tr>
              <td class="mono font-semibold">${p._id}</td>
              <td>${p.provider}</td>
              <td class="mono font-semibold" style="color:var(--primary);">${p.model_pattern}</td>
              <td>${(p.effective_from || "").slice(0, 10)} → ${p.effective_to ? p.effective_to.slice(0, 10) : "Vô hạn"}</td>
              <td class="n num">$${p.rates.uncached_input}</td>
              <td class="n num text-emerald font-semibold">$${p.rates.cache_read_input}</td>
              <td class="n num">$${p.rates.standard_output}</td>
            </tr>`
            )
            .join("")}
        </tbody>
      </table>`;

    // Điền danh sách model trong máy tính
    const select = $("calcModelSelect");
    if (select) {
      select.innerHTML = rows
        .map(
          (p) =>
            `<option value="${p._id}">${p.provider.toUpperCase()} — ${p.model_pattern} (${p._id})</option>`
        )
        .join("");
    }

    runCalculator();
    refreshIcons();
  } catch (err) {
    showToast("Lỗi tải bảng giá: " + err.message, "error");
  }
}

function runCalculator() {
  const modelId = $("calcModelSelect").value;
  const input = Number($("calcInputTokens").value) || 0;
  const cacheRead = Number($("calcCacheReadTokens").value) || 0;
  const output = Number($("calcOutputTokens").value) || 0;

  if (cacheRead > input) {
    $("calcBox").innerHTML = `
      <div style="color:var(--danger); font-weight:600; padding:12px;">
        ⚠️ Lỗi vi phạm hợp đồng dữ liệu: Cache read (${cacheRead}) không được vượt quá Input tokens (${input})!
      </div>`;
    return;
  }

  const rule = _pricingRows.find((p) => p._id === modelId) || _pricingRows[0];
  if (!rule) return;

  const cost = spanCostFormula({ input, cache_read: cacheRead, output }, rule.rates);
  const uncached = input - cacheRead;
  const isC1 = input === 2100 && cacheRead === 1536 && output === 420 && rule._id === "price_openai_gpt4o_q3";
  const diffC1 = Math.abs(cost - 0.00753);

  $("calcBox").innerHTML = `
    <div style="font-size:12px; font-weight:600; text-transform:uppercase; color:var(--muted); margin-bottom:6px;">Kết quả Mô phỏng Chi phí</div>
    <div style="font-size:32px; font-weight:700;" class="num text-emerald">$${cost.toFixed(5)} USD</div>
    <div style="margin:8px 0 14px; font-size:12.5px;">
      ${
        isC1
          ? diffC1 < 1e-5
            ? '<span class="badge badge-success font-semibold">✓ Khớp hoàn toàn Case C1 ($0.00753 USD)</span>'
            : '<span class="badge badge-danger">Lệch số liệu kiểm nghiệm C1</span>'
          : '<span class="badge badge-neutral">Mô phỏng tùy biến</span>'
      }
    </div>

    <div class="math-formula-card" style="padding:14px;">
      <div class="math-expr-wrap" style="padding:10px 8px;">
        <div class="math-expr" style="font-size:12.5px;">
          <span class="math-var">C<sub>span</sub></span>
          <span class="math-eq">=</span>
          <div class="math-fraction">
            <div class="math-num" style="font-size:11.5px;">
              (${uncached.toLocaleString()} &times; $${rule.rates.uncached_input})
              + (${cacheRead.toLocaleString()} &times; $${rule.rates.cache_read_input})
              + (${output.toLocaleString()} &times; $${rule.rates.standard_output})
            </div>
            <div class="math-den">1,000,000</div>
          </div>
          <span class="math-eq">=</span>
          <span class="math-var" style="font-size:14px;">$${cost.toFixed(5)}</span>
        </div>
      </div>

      <div class="math-steps">
        <div class="math-step-row">
          <div class="math-step-label">
            <span class="badge badge-chain">Uncached</span>
            <span>${uncached.toLocaleString()} &times; $${rule.rates.uncached_input}/1M</span>
          </div>
          <span class="math-step-val">$${((uncached * rule.rates.uncached_input) / 1e6).toFixed(5)}</span>
        </div>
        <div class="math-step-row">
          <div class="math-step-label">
            <span class="badge badge-success">Cache Hit</span>
            <span>${cacheRead.toLocaleString()} &times; $${rule.rates.cache_read_input}/1M</span>
          </div>
          <span class="math-step-val text-emerald">$${((cacheRead * rule.rates.cache_read_input) / 1e6).toFixed(5)}</span>
        </div>
        <div class="math-step-row">
          <div class="math-step-label">
            <span class="badge badge-llm">Output</span>
            <span>${output.toLocaleString()} &times; $${rule.rates.standard_output}/1M</span>
          </div>
          <span class="math-step-val">$${((output * rule.rates.standard_output) / 1e6).toFixed(5)}</span>
        </div>
      </div>
    </div>
  `;
}

$("calcModelSelect").addEventListener("change", runCalculator);
$("calcInputTokens").addEventListener("input", runCalculator);
$("calcCacheReadTokens").addEventListener("input", runCalculator);
$("calcOutputTokens").addEventListener("input", runCalculator);

$("btnPresetC1").addEventListener("click", () => {
  $("calcModelSelect").value = "price_openai_gpt4o_q3";
  $("calcInputTokens").value = 2100;
  $("calcCacheReadTokens").value = 1536;
  $("calcOutputTokens").value = 420;
  runCalculator();
  showToast("Đã nạp bộ tham số Case C1", "info");
});

// --- Telemetry trực tiếp (tích hợp máy chủ OpenCode) ---
async function loadLive() {
  let st;
  try {
    st = await (await fetch("/api/oc/status")).json();
  } catch {
    st = { reachable: false, error: "Không kết nối được tới dashboard backend" };
  }

  $("ocStatus").innerHTML = st.reachable
    ? `
      <div style="padding:14px 18px; display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:10px;">
        <div>
          <span style="font-weight:600; font-size:14px;">OpenCode Telemetry Server:</span>
          ${pill("ONLINE", "success")}
          <span style="font-size:12.5px; color:var(--muted); margin-left:8px;">${st.sessions} phiên sẵn sàng</span>
        </div>
        <div style="font-size:12px; color:var(--muted);">
          Xác thực: <b>${st.auth_configured ? "Đã cấu hình mật khẩu" : "Chưa cấu hình (OPENCODE_SERVER_PASSWORD)"}</b>
        </div>
      </div>`
    : `
      <div class="empty-state">
        ⚠️ Chưa kết nối được OpenCode server (${st.error || "offline"}).<br>
        Hãy chạy <span class="mono">opencode serve</span> và kiểm tra cấu hình trong .env.
      </div>`;

  if (!st.reachable) {
    clearOcSessions();
    return;
  }

  try {
    await loadOcSessions();
  } catch (err) {
    showOcSessionsError(err);
  }
}

let _ocSig = "";
function clearOcSessions() {
  $("ocSessions").innerHTML = "";
  delete $("ocSessions").dataset.rendered;
  window._ocRows = [];
}

function showOcSessionsError(err) {
  clearOcSessions();
  $("ocSessions").textContent = "Không tải được danh sách phiên: " + err.message;
}

async function loadOcSessions() {
  const response = await fetch("/api/oc/sessions");
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
  if (!Array.isArray(data)) throw new Error("Phản hồi danh sách phiên không hợp lệ");
  renderOcSessions(data);
}

function renderOcSessions(rows) {
  window._ocRows = rows;
  const sig = rows.map((s) => s.id + ":" + s.updated + ":" + s.tracked).join("|");
  if (sig === _ocSig && $("ocSessions").dataset.rendered) return;
  _ocSig = sig;
  $("ocSessions").dataset.rendered = "1";

  $("ocSessions").innerHTML = `
    <table>
      <thead>
        <tr>
          <th>Session ID</th>
          <th>Tiêu đề Phiên</th>
          <th>Mô hình (Model)</th>
          <th class="n">Chi phí Báo cáo</th>
          <th>Cập nhật</th>
          <th class="n">Thao tác</th>
        </tr>
      </thead>
      <tbody>
        ${rows
          .map(
            (s) => `
          <tr>
            <td class="mono font-semibold" style="color:var(--primary);">${String(s.id).slice(0, 18)}…</td>
            <td>${escapeHtml((s.title || "").slice(0, 50))}</td>
            <td class="mono">${s.model || "-"}</td>
            <td class="n num font-semibold">${s.cost == null ? "-" : "$" + Number(s.cost).toFixed(5)}</td>
            <td>${s.updated ? fmtT(s.updated) : "-"}</td>
            <td class="n">
              ${
                s.tracked
                  ? pill("Đang theo dõi", "info")
                  : `<button class="btn btn-primary btn-sm" data-track="${s.id}">Theo dõi</button>`
              }
            </td>
          </tr>`
          )
          .join("")}
      </tbody>
    </table>`;

  document.querySelectorAll("#ocSessions [data-track]").forEach((b) =>
    b.addEventListener("click", () => trackSession(b.dataset.track))
  );
  refreshIcons();
}

function syncNote(t) {
  const el = $("ocSync");
  if (el) el.textContent = t;
}

async function trackSession(id) {
  $("ocResult").innerHTML = `<div class="loading-state">Đang nạp dữ liệu telemetry + tính toán chi phí cho ${id}…</div>`;
  try {
    const r = await fetch("/api/oc/ingest", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-TraceLeaf-Request": "1",
      },
      body: JSON.stringify({ session_id: id }),
    });
    const d = await r.json();
    if (!r.ok) {
      $("ocResult").innerHTML = `<div class="empty-state" style="color:var(--danger);">Lỗi ingest: ${d.error}</div>`;
      showToast("Lỗi ingest: " + d.error, "error");
      return;
    }
    renderTrackResult(d);
    showToast(`Đã theo dõi thành công phiên ${id}`, "success");
    loadLive();
  } catch (err) {
    showToast("Lỗi kết nối ingest: " + err.message, "error");
  }
}

function renderTrackResult(d) {
  $("ocResult").innerHTML = `
    <div style="display:flex; flex-direction:column; gap:12px;">
      <div style="display:flex; justify-content:space-between; align-items:center;">
        <div>
          <span style="font-size:12px; color:var(--muted); text-transform:uppercase;">Trace tương ứng:</span>
          <span class="mono font-semibold" style="font-size:15px; color:var(--primary); margin-left:6px;">${d.trace_id}</span>
        </div>
        <div style="display:flex; gap:8px;">
          <button class="btn btn-outline btn-sm" id="ocOpen">Mở Waterfall Trace</button>
          <button class="btn btn-outline btn-sm" id="ocReload">Tải lại</button>
        </div>
      </div>

      <div class="kpi-grid" style="margin-bottom:0;">
        <div class="kpi-card">
          <div class="kpi-title">Tổng Spans</div>
          <div class="kpi-value">${d.spans}</div>
          <div class="kpi-sub">${d.llm} LLM + ${d.tool} TOOL</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-title">TraceLeaf Tính toán</div>
          <div class="kpi-value text-emerald">$${Number(d.computed_cost_usd).toFixed(5)}</div>
          <div class="kpi-sub">Báo cáo: $${d.reported_cost_usd} USD</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-title">Worker Thẩm định</div>
          <div class="kpi-value">${d.worker_processed}</div>
          <div class="kpi-sub">Cờ ảo giác: ${d.hallucination_flags}</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-title">Tỷ lệ Khớp giá</div>
          <div class="kpi-value">${d.priced_spans}/${d.llm}</div>
          <div class="kpi-sub">${d.unpriced_models && d.unpriced_models.length ? "Thiếu giá: " + d.unpriced_models.join(", ") : "100% Khớp giá"}</div>
        </div>
      </div>
    </div>
  `;

  $("ocOpen").addEventListener("click", () => openTrace(d.trace_id));
  $("ocReload").addEventListener("click", loadLive);
  refreshIcons();
}

if ($("btnRefreshLive")) {
  $("btnRefreshLive").addEventListener("click", () => {
    loadLive();
    showToast("Đã quét phiên OpenCode", "info");
  });
}

// --- Trang tối ưu NoSQL và MongoDB ---
const SCHEMA_PRESETS = {
  valid: {
    trace_id: "tr_manual_test_01",
    span_kind: "LLM",
    operation_name: "chat",
    start_time: new Date().toISOString(),
    status: { code: "OK" },
    duration_ms: 120,
    model_config: { response_model: "gpt-4o" },
    usage: { input_tokens: 100, output_tokens: 50 },
  },
  invalid_kind: {
    trace_id: "tr_manual_test_02",
    span_kind: "INVALID_KIND",
    operation_name: "chat",
    start_time: new Date().toISOString(),
    status: { code: "OK" },
  },
  missing_op: {
    trace_id: "tr_manual_test_03",
    span_kind: "TOOL",
    start_time: new Date().toISOString(),
    status: { code: "OK" },
  },
  wrong_type: {
    trace_id: "tr_manual_test_04",
    span_kind: "LLM",
    operation_name: "chat",
    start_time: new Date().toISOString(),
    duration_ms: "800ms",
    status: { code: "OK" },
  },
};

async function loadNoSql() {
  await Promise.all([loadDbStats(), loadCdcStats()]);
  setupSchemaSandbox();
  if ($("btnRunExplain")) $("btnRunExplain").onclick = runExplainPlan;
  if ($("btnTestValidation")) $("btnTestValidation").onclick = testSchemaValidation;
  if ($("btnRefreshNoSql")) {
    $("btnRefreshNoSql").onclick = () => {
      loadNoSql();
      showToast("Đã làm mới thông số MongoDB", "info");
    };
  }
}

async function loadDbStats() {
  const container = $("nosqlDbCards");
  const table = $("nosqlIndexTable");
  if (!container) return;

  try {
    const res = await (await fetch("/api/db/stats")).json();
    if (res.error) {
      showToast("Lỗi tải MongoDB stats: " + res.error, "error");
      return;
    }

    const db = res.database;
    const spans = res.spans;

    const fmtBytes = (b) => {
      if (b >= 1024 * 1024) return (b / (1024 * 1024)).toFixed(2) + " MB";
      if (b >= 1024) return (b / 1024).toFixed(1) + " KB";
      return b + " B";
    };

    container.innerHTML = [
      { title: "Dung lượng Gốc (Data Size)", val: fmtBytes(db.data_size_bytes), sub: `${db.objects.toLocaleString()} docs trong ${db.collections} collections` },
      { title: "Dung lượng Nén (Storage)", val: fmtBytes(db.storage_size_bytes), sub: `WiredTiger compression: ${db.compression_ratio}x` },
      { title: "Tổng Bộ nhớ Chỉ mục (RAM)", val: fmtBytes(db.index_size_bytes), sub: `${db.indexes} indexes đang hoạt động` },
      { title: "Kích thước Spans Collection", val: fmtBytes(spans.storage_size_bytes), sub: `${spans.count} spans · TB ${spans.avg_obj_size_bytes}B/doc` },
    ]
      .map(
        (k) => `
      <div class="kpi-card">
        <div class="kpi-title">${k.title}</div>
        <div class="kpi-value">${k.val}</div>
        <div class="kpi-sub">${k.sub}</div>
      </div>`
      )
      .join("");

    const indexSizes = spans.index_sizes || {};
    const totalSpansIndexSize = spans.total_index_size || 1;

    table.innerHTML = `
      <table>
        <thead>
          <tr>
            <th>Tên Chỉ mục (Index Name)</th>
            <th>Loại Chỉ mục (Index Type)</th>
            <th>Mục đích Tối ưu hóa</th>
            <th class="n">Dung lượng RAM</th>
            <th class="n">Tỷ trọng</th>
          </tr>
        </thead>
        <tbody>
          ${Object.entries(indexSizes)
            .map(([name, bytes]) => {
              let typeBadge = '<span class="badge badge-neutral">Standard</span>';
              let desc = "Khóa chính tự động";

              if (name.includes("partial")) {
                typeBadge = '<span class="badge badge-success font-semibold">Partial Index (Tiết kiệm)</span>';
                desc = name.includes("hallucination") ? "Chỉ index span có flag ảo giác = true" : "Chỉ index span lỗi/ngắt mạch";
              } else if (name.includes("ttl")) {
                typeBadge = '<span class="badge badge-warning font-semibold">TTL + Partial</span>';
                desc = "Tự động xóa sau 14 ngày (chỉ staging)";
              } else if (name.includes("trace_start")) {
                typeBadge = '<span class="badge badge-info">Compound</span>';
                desc = "Tái lập cây trace & sắp xếp start_time";
              }

              const pct = ((bytes / totalSpansIndexSize) * 100).toFixed(1);
              return `
              <tr>
                <td class="mono font-semibold" style="color:var(--primary);">${name}</td>
                <td>${typeBadge}</td>
                <td>${desc}</td>
                <td class="n num font-semibold">${fmtBytes(bytes)}</td>
                <td class="n num">${pct}%</td>
              </tr>`;
            })
            .join("")}
        </tbody>
      </table>`;

    refreshIcons();
  } catch (err) {
    showToast("Lỗi kết nối /api/db/stats: " + err.message, "error");
  }
}

async function runExplainPlan() {
  const queryType = $("explainQueryType").value;
  const container = $("explainResults");
  if (!container) return;

  container.innerHTML = `<div class="loading-state">Đang thực thi explain("executionStats") trên MongoDB replica set…</div>`;

  try {
    const res = await (await fetch("/api/db/explain", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-TraceLeaf-Request": "1",
      },
      body: JSON.stringify({ query_type: queryType }),
    })).json();

    if (res.error) {
      container.innerHTML = `<div class="empty-state" style="color:var(--danger);">Lỗi Explain: ${res.error}</div>`;
      return;
    }

    const idx = res.indexed;
    const unidx = res.unindexed;
    const imp = res.improvement;

    container.innerHTML = `
      <div style="margin-bottom:14px; padding:10px 14px; background:var(--bg-subtle); border-radius:var(--radius-sm); border:1px solid var(--line); font-size:13px;">
        <b>Kịch bản:</b> ${res.description} &middot; <span class="mono" style="color:var(--muted); font-size:11.5px;">Filter: ${JSON.stringify(res.filter)}</span>
      </div>

      <div class="two-col-grid mb-3">
        <!-- Unindexed Column -->
        <div style="background:var(--bg-subtle); border:1px solid var(--danger); border-radius:var(--radius); padding:16px;">
          <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:12px;">
            <span class="badge badge-danger font-semibold">COLLSCAN (Không Index)</span>
            <span class="mono" style="font-size:11px; color:var(--muted);">${unidx.indexUsed}</span>
          </div>
          <div style="display:flex; flex-direction:column; gap:8px; font-size:13px;">
            <div style="display:flex; justify-content:space-between;">
              <span style="color:var(--muted);">Giai đoạn thực thi (Stage):</span>
              <b class="mono" style="color:var(--danger);">${unidx.stage}</b>
            </div>
            <div style="display:flex; justify-content:space-between;">
              <span style="color:var(--muted);">Tài liệu phải quét (totalDocsExamined):</span>
              <b class="num" style="font-size:16px; color:var(--danger);">${unidx.totalDocsExamined}</b>
            </div>
            <div style="display:flex; justify-content:space-between;">
              <span style="color:var(--muted);">Khóa index duyệt (totalKeysExamined):</span>
              <b class="num">${unidx.totalKeysExamined}</b>
            </div>
            <div style="display:flex; justify-content:space-between;">
              <span style="color:var(--muted);">Thời gian thực thi:</span>
              <b class="num">${unidx.executionTimeMillis} ms</b>
            </div>
          </div>
        </div>

        <!-- Indexed Column -->
        <div style="background:var(--bg-subtle); border:1px solid var(--primary); border-radius:var(--radius); padding:16px;">
          <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:12px;">
            <span class="badge badge-success font-semibold">IXSCAN (Có Index / Partial)</span>
            <span class="mono" style="font-size:11px; color:var(--primary); font-weight:600;">${idx.indexUsed}</span>
          </div>
          <div style="display:flex; flex-direction:column; gap:8px; font-size:13px;">
            <div style="display:flex; justify-content:space-between;">
              <span style="color:var(--muted);">Giai đoạn thực thi (Stage):</span>
              <b class="mono" style="color:var(--primary);">${idx.stage}</b>
            </div>
            <div style="display:flex; justify-content:space-between;">
              <span style="color:var(--muted);">Tài liệu phải quét (totalDocsExamined):</span>
              <b class="num" style="font-size:16px; color:var(--primary);">${idx.totalDocsExamined}</b>
            </div>
            <div style="display:flex; justify-content:space-between;">
              <span style="color:var(--muted);">Khóa index duyệt (totalKeysExamined):</span>
              <b class="num">${idx.totalKeysExamined}</b>
            </div>
            <div style="display:flex; justify-content:space-between;">
              <span style="color:var(--muted);">Thời gian thực thi:</span>
              <b class="num">${idx.executionTimeMillis} ms</b>
            </div>
          </div>
        </div>
      </div>

      <div style="padding:12px 16px; background:var(--primary-bg); border:1px solid var(--primary); border-radius:var(--radius-sm); display:flex; justify-content:space-between; align-items:center;">
        <div>
          <span style="font-weight:700; color:var(--primary-hover);">Kết luận Tối ưu NoSQL:</span>
          <span style="font-size:13px; margin-left:6px;">Chỉ mục giúp giảm <b>${imp.docs_scanned_reduced}</b> tài liệu không cần đọc từ đĩa (Hiệu quả gấp <b>${imp.ratio}x</b> lần).</span>
        </div>
        <span class="badge badge-success" style="font-size:12px;">TỐI ƯU HÓA HOÀN HẢO</span>
      </div>
    `;

    refreshIcons();
  } catch (err) {
    container.innerHTML = `<div class="empty-state" style="color:var(--danger);">Lỗi gọi explain: ${err.message}</div>`;
  }
}

function setupSchemaSandbox() {
  const sel = $("schemaPresetSelect");
  const txt = $("schemaDocInput");
  if (!sel || !txt) return;

  if (!txt.value) {
    txt.value = JSON.stringify(SCHEMA_PRESETS.valid, null, 2);
  }

  sel.onchange = () => {
    const val = sel.value;
    if (SCHEMA_PRESETS[val]) {
      txt.value = JSON.stringify(SCHEMA_PRESETS[val], null, 2);
    }
  };
}

async function testSchemaValidation() {
  const txt = $("schemaDocInput");
  const resBox = $("schemaValidationResult");
  if (!txt || !resBox) return;

  let doc;
  try {
    doc = JSON.parse(txt.value);
  } catch (parseErr) {
    resBox.innerHTML = `<div class="message-bubble" style="border-left:3px solid var(--danger); color:var(--danger);">Lỗi cú pháp JSON: ${parseErr.message}</div>`;
    return;
  }

  resBox.innerHTML = `<div class="loading-state" style="padding:12px;">Đang gửi payload tới MongoDB validator…</div>`;

  try {
    const res = await fetch("/api/db/validate-test", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-TraceLeaf-Request": "1",
      },
      body: JSON.stringify({ document: doc }),
    });

    const data = await res.json();
    if (res.ok && data.valid) {
      resBox.innerHTML = `
        <div style="padding:12px 14px; background:var(--ok-bg); border:1px solid var(--primary); border-radius:var(--radius-sm);">
          <div style="font-weight:700; color:var(--ok-ink); font-size:13px;">✓ MONGODB CHẤP NHẬN TÀI LIỆU (VALID)</div>
          <div style="font-size:12px; color:var(--ink-secondary); margin-top:4px;">${data.message}</div>
        </div>`;
    } else {
      resBox.innerHTML = `
        <div style="padding:12px 14px; background:var(--danger-bg); border:1px solid var(--danger); border-radius:var(--radius-sm);">
          <div style="font-weight:700; color:var(--danger-ink); font-size:13px;">✗ BẮT LỖI TỪ CHỐI TỪ MONGODB: ${data.error_name || "Lỗi Validator"}</div>
          <div style="font-size:12px; color:var(--danger-ink); margin-top:4px;">Mã lỗi NoSQL: <b>${data.error_code}</b> &middot; Quy tắc: <span class="mono">validationLevel="strict", validationAction="error"</span></div>
          <pre class="mono" style="margin-top:8px; font-size:11px; max-height:120px; overflow-y:auto; background:var(--panel); padding:8px; border-radius:4px;">${escapeHtml(typeof data.details === "object" ? JSON.stringify(data.details, null, 2) : data.details || data.message)}</pre>
        </div>`;
    }
  } catch (err) {
    resBox.innerHTML = `<div class="message-bubble" style="border-left:3px solid var(--danger); color:var(--danger);">Lỗi kết nối: ${err.message}</div>`;
  }
}

async function loadCdcStats() {
  const box = $("nosqlCdcContent");
  if (!box) return;

  try {
    const res = await (await fetch("/api/db/cdc-stats")).json();
    const cdc = res.cdc_metrics || {};

    box.innerHTML = `
      <div style="display:flex; flex-direction:column; gap:10px; font-size:13px;">
        <div style="display:flex; justify-content:space-between; align-items:center; padding:10px 12px; background:var(--bg-subtle); border-radius:var(--radius-sm); border:1px solid var(--line);">
          <span>Trạng thái Change Streams:</span>
          <span class="badge ${cdc.stream_active ? "badge-success" : "badge-neutral"}">
            ${cdc.stream_active ? "● Đang lắng nghe Oplog" : "Polling fallback"}
          </span>
        </div>
        <div style="display:flex; justify-content:space-between; padding:8px 12px; border-bottom:1px solid var(--line);">
          <span style="color:var(--muted);">Cơ chế sao chép:</span>
          <b class="mono">Single-node Replica Set (${res.replica_set})</b>
        </div>
        <div style="display:flex; justify-content:space-between; padding:8px 12px; border-bottom:1px solid var(--line);">
          <span style="color:var(--muted);">Collection được watch:</span>
          <b class="mono">${res.stream_collection} (insert, update, replace)</b>
        </div>
        <div style="display:flex; justify-content:space-between; padding:8px 12px; border-bottom:1px solid var(--line);">
          <span style="color:var(--muted);">Tổng số sự kiện CDC đã bắt:</span>
          <b class="num font-semibold" style="color:var(--primary); font-size:15px;">${(cdc.total_events || 0).toLocaleString()}</b>
        </div>
        <div style="display:flex; justify-content:space-between; padding:8px 12px;">
          <span style="color:var(--muted);">Thời điểm sự kiện gần nhất:</span>
          <span>${cdc.last_event_at ? fmtT(cdc.last_event_at) : "Chưa có sự kiện mới"}</span>
        </div>
      </div>
    `;
    refreshIcons();
  } catch (err) {
    box.innerHTML = `<div class="empty-state">Lỗi kết nối CDC metrics: ${err.message}</div>`;
  }
}

if ($("btnRefreshNoSql")) {
  $("btnRefreshNoSql").addEventListener("click", () => {
    loadNoSql();
    showToast("Đã làm mới thông số MongoDB", "info");
  });
}
if ($("btnRunExplain")) {
  $("btnRunExplain").addEventListener("click", runExplainPlan);
}
if ($("btnTestValidation")) {
  $("btnTestValidation").addEventListener("click", testSchemaValidation);
}

// --- Lịch sử: báo cáo vật hóa được làm mới thủ công ---
let _historyFilters = {};
let _historyData = null;
let _historyRequest = 0;
let _historyCostChart = null;
let _historyCacheChart = null;

const historyPercent = (value) => value == null ? "—" : `${(Number(value) * 100).toFixed(1)}%`;
const historyNumber = (value) => Number(value || 0).toLocaleString("vi-VN");
const historyDimension = (value) => escapeHtml(value == null || value === "" ? "Chưa xác định" : String(value));

function historyError(message) {
  $("historyError").textContent = message;
  $("historyError").hidden = !message;
}

async function loadHistory() {
  const request = ++_historyRequest;
  const params = new URLSearchParams();
  Object.entries(_historyFilters).forEach(([key, value]) => {
    if (value) params.set(key, value);
  });
  if (!_historyData) {
    $("historyEmpty").textContent = "Đang tải báo cáo…";
    $("historyEmpty").hidden = false;
  }
  try {
    const response = await fetch(`/api/history${params.size ? "?" + params.toString() : ""}`);
    if (!response.ok) throw new Error("read_failed");
    const data = await response.json();
    if (request !== _historyRequest) return;
    _historyData = data;
    historyError("");
    renderHistory(data);
  } catch (_) {
    if (request !== _historyRequest) return;
    if (!_historyData) $("historyEmpty").hidden = true;
    historyError("Không thể đọc báo cáo.");
  }
}

function historySelect(id, options, selected) {
  const select = $(id);
  select.replaceChildren(new Option("Tất cả", ""));
  (options || []).forEach((value) => select.add(new Option(value, value)));
  if (selected && !(options || []).includes(selected)) {
    select.add(new Option(`${selected} (không còn dữ liệu)`, selected));
  }
  select.value = selected || "";
}

function renderHistory(data) {
  const range = data.available_range || {};
  $("historyFrom").value = _historyFilters.from || range.from || "";
  $("historyTo").value = _historyFilters.to || range.to || "";
  const options = data.options || {};
  historySelect("historyWorkspace", options.workspaces, _historyFilters.workspace);
  historySelect("historyKind", options.kinds, _historyFilters.kind);
  historySelect("historyProvider", options.providers, _historyFilters.provider);
  historySelect("historyModel", options.models, _historyFilters.model);
  $("historyNote").textContent = data.refreshed_at ? `Lần tổng hợp bắt đầu: ${fmtT(data.refreshed_at)}` : "";
  const never = data.status === "never_refreshed";
  const empty = !never && !(data.summary && data.summary.span_count);
  $("historyEmpty").className = "empty-state";
  $("historyEmpty").textContent = never ? "Chưa tạo báo cáo. Chọn Làm mới báo cáo." : "Không có dữ liệu phù hợp.";
  $("historyEmpty").hidden = !(never || empty);
  $("historyContent").hidden = never;
  const summary = data.summary || {};
  $("historyKpis").innerHTML = [
    ["Chi phí đã tính (USD)", "$" + fmt$(summary.cost_usd || 0), ""],
    ["Tổng span", historyNumber(summary.span_count), `${historyNumber(summary.llm_calls)} lượt LLM`],
    ["Cache hit", historyPercent(summary.cache_hit_ratio), ""],
    ["Chưa tính phí", historyNumber(summary.unpriced_span_count), "span"],
  ].map(([title, value, sub]) => `<div class="kpi-card"><div class="kpi-title">${escapeHtml(title)}</div><div class="kpi-value">${escapeHtml(value)}</div><div class="kpi-sub">${escapeHtml(sub)}</div></div>`).join("");
  const breakdown = data.breakdown || [];
  $("historyBreakdown").innerHTML = `<table><thead><tr><th>Workspace</th><th>Loại span</th><th>Provider</th><th>Model</th><th>Số span</th><th>Chi phí (USD)</th><th>Chưa tính phí</th><th>Input</th><th>Output</th><th>Cache read</th><th>Cache write</th><th>Reasoning</th></tr></thead><tbody>${breakdown.map((row) => `<tr><td>${historyDimension(row.workspace_id)}</td><td>${historyDimension(row.span_kind)}</td><td>${historyDimension(row.provider)}</td><td>${historyDimension(row.model)}</td><td>${historyNumber(row.span_count)}</td><td>$${fmt$(row.cost_usd)}</td><td>${historyNumber(row.unpriced_span_count)}</td><td>${historyNumber(row.input_tokens)}</td><td>${historyNumber(row.output_tokens)}</td><td>${historyNumber(row.cache_read_tokens)}</td><td>${historyNumber(row.cache_write_tokens)}</td><td>${historyNumber(row.reasoning_tokens)}</td></tr>`).join("")}</tbody></table>`;
  $("historyQuality").innerHTML = `<table><thead><tr><th>Evaluator</th><th>Model đánh giá</th><th>Span đã đánh giá</th><th>Span gắn cờ</th><th>Tỷ lệ gắn cờ</th></tr></thead><tbody>${(data.quality || []).map((row) => `<tr><td>${historyDimension(row.evaluator_type)}</td><td>${historyDimension(row.evaluator_model)}</td><td>${historyNumber(row.evaluated_span_count)}</td><td>${historyNumber(row.flagged_span_count)}</td><td>${historyPercent(row.flagged_ratio)}</td></tr>`).join("")}</tbody></table>`;
  renderHistoryCharts(data);
}

function renderHistoryCharts(data) {
  if (_historyCostChart) _historyCostChart.destroy();
  if (_historyCacheChart) _historyCacheChart.destroy();
  _historyCostChart = _historyCacheChart = null;
  const daily = data.daily || [];
  const hasChart = typeof Chart !== "undefined";
  $("historyCharts").hidden = !hasChart || !daily.length;
  $("historyDailyFallback").hidden = hasChart || !daily.length;
  if (!hasChart) {
    $("historyDailyFallback").innerHTML = `<table><thead><tr><th>Ngày (UTC)</th><th>Chi phí (USD)</th><th>Cache hit</th></tr></thead><tbody>${daily.map((row) => `<tr><td>${escapeHtml(String(row.day))}</td><td>$${fmt$(row.cost_usd)}</td><td>${historyPercent(row.cache_hit_ratio)}</td></tr>`).join("")}</tbody></table>`;
    return;
  }
  if (!daily.length || data.status === "never_refreshed") return;
  const dark = document.documentElement.dataset.theme === "dark";
  const ink = dark ? "#cbd5e1" : "#475569";
  const grid = dark ? "#334155" : "#e2e8f0";
  const labels = daily.map((row) => row.day);
  // Các ngày rời rạc cần cột riêng thay vì những điểm sát mép không có đường nối.
  const sparse = daily.length <= 4;
  const valueLabels = {
    id: "historyValueLabels",
    afterDatasetsDraw(chart) {
      const { ctx, chartArea } = chart;
      const dataset = chart.data.datasets[0];
      ctx.save();
      ctx.fillStyle = ink;
      ctx.font = "600 11px " + Chart.defaults.font.family;
      ctx.textAlign = "center";
      ctx.textBaseline = "bottom";
      chart.getDatasetMeta(0).data.forEach((element, index) => {
        const value = dataset.data[index];
        if (value == null) return;
        const text = dataset.label === "USD" ? "$" + fmt$(value) : `${Number(value).toFixed(1)}%`;
        const halfWidth = ctx.measureText(text).width / 2;
        const x = Math.max(chartArea.left + halfWidth, Math.min(element.x, chartArea.right - halfWidth));
        ctx.fillText(text, x, Math.max(chartArea.top - 4, element.y - 6));
      });
      ctx.restore();
    },
  };
  const chart = (id, label, values, color) => new Chart($(id), {
    type: sparse ? "bar" : "line",
    data: { labels, datasets: [{
      label, data: values, borderColor: color, backgroundColor: color,
      maxBarThickness: 56, borderRadius: 4, spanGaps: false,
      segment: sparse ? undefined : { borderColor: (ctx) => Date.parse(labels[ctx.p1DataIndex]) - Date.parse(labels[ctx.p0DataIndex]) > 86400000 ? "transparent" : color },
    }] },
    plugins: sparse ? [valueLabels] : [],
    options: { responsive: true, maintainAspectRatio: false, animation: sparse ? false : undefined, layout: { padding: { top: sparse ? 20 : 0 } }, scales: {
      x: { ticks: { color: ink }, grid: { color: grid } },
      y: { beginAtZero: true, suggestedMax: label === "Cache hit (%)" ? 100 : undefined, ticks: { color: ink }, grid: { color: grid } },
    }, plugins: { legend: { display: !sparse, labels: { color: ink } } } },
  });
  _historyCostChart = chart("historyCostChart", "USD", daily.map((row) => row.cost_usd), "#10b981");
  _historyCacheChart = chart("historyCacheChart", "Cache hit (%)", daily.map((row) => row.cache_hit_ratio == null ? null : row.cache_hit_ratio * 100), "#3b82f6");
}

async function refreshHistory() {
  const button = $("historyRefresh");
  button.disabled = true;
  try {
    const response = await fetch("/api/history/refresh", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-TraceLeaf-Request": "1" },
      body: JSON.stringify({}),
    });
    if (!response.ok) {
      historyError(response.status === 409 ? "Không thể làm mới: báo cáo đang được làm mới hoặc collection không khớp định dạng." : "Không thể hoàn tất làm mới báo cáo.");
      return;
    }
    await loadHistory();
  } catch (_) {
    historyError("Không thể hoàn tất làm mới báo cáo.");
  } finally {
    button.disabled = false;
  }
}

$("historyFilterForm").addEventListener("submit", (event) => {
  event.preventDefault();
  _historyFilters = {
    from: $("historyFrom").value, to: $("historyTo").value,
    workspace: $("historyWorkspace").value, kind: $("historyKind").value,
    provider: $("historyProvider").value, model: $("historyModel").value,
  };
  loadHistory();
});
$("historyReset").addEventListener("click", () => {
  _historyFilters = {};
  loadHistory();
});
$("historyRefresh").addEventListener("click", () => {
  showConfirm("Làm mới báo cáo", "Tổng hợp lại toàn bộ dữ liệu nguồn còn lưu; bộ lọc hiện tại không giới hạn lần làm mới.", refreshHistory);
});

// --- Kiểm tra snapshot chỉ khi người dùng yêu cầu ---
let _integrityResult = null;
let _integrityBusy = false;
let _integrityRequest = 0;

const INTEGRITY_STATUSES = {
  MATCH: ["Khớp", "success"],
  REFRESH_REQUIRED: ["Cần làm mới", "warning"],
  MISMATCH: ["Chênh lệch cần kiểm tra", "danger"],
  INSUFFICIENT_EVIDENCE: ["Chưa đủ dữ liệu kết luận", "neutral"],
};
const INTEGRITY_NAMES = {
  trace_costs: "Chi phí trace và span còn lưu",
  orphan_spans: "Span thiếu trace cha",
  history_consistency: "Đối soát lịch sử",
  processing_completeness: "Mức độ hoàn tất xử lý",
  budget_reconciliation: "Đối chiếu ngân sách",
};
const INTEGRITY_REASONS = {
  invalid_cost_data: "Dữ liệu chi phí không hữu hạn hoặc không hợp lệ",
  unpriced_spans: "Có span chưa được tính phí",
  no_spans_for_total: "Không còn span để đối chiếu tổng",
  retention_possible: "Có dấu vết staging; chưa đủ bằng chứng về dữ liệu còn lưu",
  trace_cost_delta: "Tổng trace lệch chi phí span còn lưu",
  missing_parent_trace: "Không tìm thấy trace cha",
  orphan_workspace_unknown: "Không xác định được workspace của span thiếu trace cha; hãy kiểm tra tất cả",
  no_spans: "Không có span để kiểm tra",
  no_traces: "Không có trace để kiểm tra",
  history_not_built: "Báo cáo lịch sử chưa được tạo",
  history_schema_incompatible: "Cấu trúc hoặc tài liệu lịch sử không tương thích",
  history_bucket_added: "Có nhóm dữ liệu nguồn chưa có trong lịch sử",
  history_bucket_removed: "Có nhóm lịch sử không còn trong nguồn",
  history_counters_changed: "Các chỉ số lịch sử khác dữ liệu nguồn",
  unpriced_span: "Span chưa có chi phí hữu hạn",
  evaluation_pending: "Đánh giá đang chờ hoặc đang xử lý",
  evaluation_unavailable: "Chưa có kết quả đánh giá đầy đủ",
  charge_ledger_missing: "Không có sổ charge để xác nhận lịch sử ngân sách",
  budget_missing: "Không có ngân sách cho workspace",
  budget_ambiguous: "Có nhiều ngân sách cho workspace",
  budget_cycle_unverifiable: "Không thể xác minh chi tiêu theo chu kỳ",
  source_cost_incomplete: "Chi phí nguồn chưa đầy đủ",
  no_workspaces: "Không có workspace để đối chiếu",
};
const integrityText = (value) => escapeHtml(value == null ? "—" : String(value));
const integrityReasons = (codes) => (codes || []).map((code) => integrityText(INTEGRITY_REASONS[code] || code)).join("; ") || "—";
const integrityStatus = (status) => {
  const [label, kind] = INTEGRITY_STATUSES[status] || [String(status || "—"), "neutral"];
  return pill(integrityText(label), kind);
};
const integrityAmount = (value) => value == null || !Number.isFinite(Number(value))
  ? "—" : Number(value).toLocaleString("en-US", { minimumFractionDigits: 5, maximumFractionDigits: 8, useGrouping: false });

// Chỉ hiển thị các trường thuộc hợp đồng báo cáo, không hiển thị dữ liệu tùy ý.
function integrityObserved(detail) {
  const fields = {
    trace: ["stored_total_usd", "retained_cost_usd", "span_count", "unpriced_span_count", "staging_span_count"],
    span: ["trace_id", "start_time", "cost_state", "evaluation_status", "has_boolean_flag"],
    history_bucket: ["key", "source", "stored", "changed_fields"],
    workspace: ["budgets", "retained_cost_usd", "unpriced_span_count"],
  };
  const nested = new Set(["day", "workspace_id", "span_kind", "provider", "model", "evaluator_type", "evaluator_model",
    "span_count", "llm_calls", "priced_span_count", "cost_usd", "unpriced_span_count", "input_tokens", "output_tokens",
    "cache_read_tokens", "cache_write_tokens", "reasoning_tokens", "evaluated_span_count", "flagged_span_count",
    "budget_id", "current_spend_usd", "cycle_start", "cycle_end"]);
  const cleanNested = (value) => {
    if (Array.isArray(value)) return value.map(cleanNested);
    if (value && typeof value === "object") return Object.fromEntries(Object.entries(value)
      .filter(([key]) => nested.has(key)).map(([key, item]) => [key, cleanNested(item)]));
    return value;
  };
  const observed = detail.observed || {};
  return Object.fromEntries((fields[detail.entity_type] || []).filter((key) => Object.hasOwn(observed, key))
    .map((key) => [key, cleanNested(observed[key])]));
}

function loadIntegrity() {
  $("integrityEmpty").hidden = Boolean(_integrityResult);
  $("integrityContent").hidden = !_integrityResult;
  $("integrityLoading").hidden = !_integrityBusy;
  $("integrityRun").disabled = _integrityBusy;
  $("integrityExport").disabled = _integrityBusy || !_integrityResult;
  if (_integrityResult) renderIntegrity(_integrityResult);
}

async function runIntegrity() {
  if (_integrityBusy) return;
  const request = ++_integrityRequest;
  const workspace = $("integrityWorkspace").value.trim();
  _integrityBusy = true;
  $("integrityError").hidden = true;
  loadIntegrity();
  try {
    const response = await fetch("/api/integrity/check", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-TraceLeaf-Request": "1" },
      body: JSON.stringify(workspace ? { workspace } : {}),
    });
    if (!response.ok) throw new Error("check_failed");
    const report = await response.json();
    if (request !== _integrityRequest) return;
    _integrityResult = report;
    renderIntegrity(report);
  } catch (_) {
    if (request !== _integrityRequest) return;
    $("integrityError").textContent = "Không thể hoàn tất kiểm tra nhất quán. Vui lòng thử lại.";
    $("integrityError").hidden = false;
  } finally {
    if (request === _integrityRequest) {
      _integrityBusy = false;
      loadIntegrity();
    }
  }
}

function renderIntegrity(report) {
  const counts = report.counts || {};
  const scope = report.scope || {};
  $("integrityMeta").innerHTML = `<b>Phạm vi kết quả:</b> ${integrityText(scope.workspace == null ? "Tất cả workspace" : scope.workspace)} · Dữ liệu còn lưu<br>
    <b>Bắt đầu:</b> ${integrityText(fmtT(report.started_at))} · <b>Kết thúc:</b> ${integrityText(fmtT(report.finished_at))} · <b>Nhất quán:</b> ${integrityText(report.consistency)}<br>
    Trace: ${integrityText(counts.traces)} · Span: ${integrityText(counts.spans)} · Ngân sách: ${integrityText(counts.budgets)} · Nhóm lịch sử: ${integrityText(counts.history_buckets)}`;
  $("integrityKpis").innerHTML = Object.entries(INTEGRITY_STATUSES).map(([status, [label]]) =>
    `<div class="kpi-card"><div class="kpi-title">${integrityText(label)}</div><div class="kpi-value">${integrityText((report.summary || {})[status])}</div><div class="kpi-sub">nhóm kiểm tra</div></div>`).join("");
  const checks = report.checks || [];
  $("integrityChecks").innerHTML = `<table><thead><tr><th>Tên nhóm</th><th>Trạng thái</th><th>Đã kiểm tra</th><th>Khớp</th><th>Lý do</th></tr></thead><tbody>${checks.map((check) =>
    `<tr><td>${integrityText(INTEGRITY_NAMES[check.id] || check.id)}</td><td>${integrityStatus(check.status)}</td><td>${integrityText(check.checked_count == null ? "Không xác định" : check.checked_count)}</td><td>${integrityText(check.matched_count)}</td><td>${integrityReasons(check.reason_codes)}${check.id === "history_consistency" && check.status === "REFRESH_REQUIRED" ? ' · <a href="#history">Mở Lịch sử để làm mới</a>' : ""}</td></tr>`).join("")}</tbody></table>`;
  $("integrityDetails").innerHTML = checks.filter((check) => (check.details || []).length).map((check) =>
    `<details class="card"><summary>${integrityText(INTEGRITY_NAMES[check.id] || check.id)} (${check.details.length})</summary><div class="table-responsive"><table><thead><tr><th>Đối tượng</th><th>ID</th><th>Workspace</th><th>Trạng thái</th><th>Delta (USD)</th><th>Lý do và quan sát</th></tr></thead><tbody>${check.details.map((detail) =>
      `<tr><td>${integrityText(detail.entity_type)}</td><td>${integrityText(typeof detail.entity_id === "object" && detail.entity_id !== null ? JSON.stringify(detail.entity_id) : detail.entity_id)}</td><td>${integrityText(detail.workspace_id)}</td><td>${integrityStatus(detail.status)}</td><td>${integrityText(integrityAmount(detail.delta_usd))}</td><td>${integrityReasons(detail.reason_codes)}<pre>${integrityText(JSON.stringify(integrityObserved(detail), null, 2))}</pre></td></tr>`).join("")}</tbody></table></div></details>`).join("");
  $("integrityEmpty").hidden = true;
  $("integrityContent").hidden = false;
}

function exportIntegrity() {
  if (!_integrityResult || _integrityBusy) return;
  const url = URL.createObjectURL(new Blob([JSON.stringify(_integrityResult, null, 2)], { type: "application/json;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = "traceleaf-integrity.json";
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 0);
}

$("integrityForm").addEventListener("submit", (event) => {
  event.preventDefault();
  runIntegrity();
});
$("integrityExport").addEventListener("click", exportIntegrity);


// --- Điều phối tải trang ---
function loadPage(p) {
  const loaders = {
    overview: loadOverview,
    history: loadHistory,
    traces: loadTraces,
    hal: loadHal,
    budget: loadBudget,
    pricing: loadPricing,
    nosql: loadNoSql,
    integrity: loadIntegrity,
    live: loadLive,
  };
  if (loaders[p]) loaders[p]();
}

function activePage() {
  const b = document.querySelector(".nav button.active");
  return b ? b.dataset.page : "overview";
}

function refreshActive() {
  if ($("waterfallOverlay").style.display === "flex") return;
  loadPage(activePage());
}

// --- Kết nối SSE thời gian thực ---
let _rtTimer = null;
function connectSSE() {
  const es = new EventSource("/api/events");
  es.onopen = () => {
    $("live").className = "live-status-pill on";
    $("live").querySelector("span").textContent = "realtime: trực tiếp";
  };
  es.onerror = () => {
    $("live").className = "live-status-pill";
    $("live").querySelector("span").textContent = "realtime: đang nối lại…";
  };

  const kick = () => {
    if (["history", "integrity"].includes(activePage()) || _rtTimer) return;
    _rtTimer = setTimeout(() => {
      _rtTimer = null;
      if (!["history", "integrity"].includes(activePage())) refreshActive();
    }, 2000);
  };

  es.addEventListener("span", kick);
  es.addEventListener("tick", kick);
}

// Phím tắt toàn cục (Escape đóng hộp thoại)
window.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    if ($("confirmModal").style.display === "flex") {
      $("confirmModal").style.display = "none";
    } else if ($("waterfallOverlay").style.display === "flex") {
      closeWaterfall();
    } else if ($("drawer").classList.contains("open")) {
      $("drawer").classList.remove("open");
    }
  }
});

// Khởi tạo
fetch("/api/pricing")
  .then((r) => r.json())
  .then((rows) => {
    _pricingRows = rows || [];
  })
  .catch(() => {});

handleHashChange();
connectSSE();
refreshIcons();

// Thăm dò nền
setInterval(() => {
  if (activePage() === "overview") loadOverview();
}, 10000);

setInterval(async () => {
  if (activePage() !== "live") return;
  if ($("ocAuto") && !$("ocAuto").checked) {
    syncNote("Tự động làm mới: Tắt");
    return;
  }
  try {
    await loadOcSessions();
    const w = await (await fetch("/api/oc/watched")).json();
    const n = (w.tracked || []).length;
    syncNote(
      n
        ? `Server đang theo dõi ${n} phiên · Quét cuối: ${w.last_sweep ? new Date(w.last_sweep).toLocaleTimeString("vi-VN") : "—"}`
        : "Chưa theo dõi phiên nào — nhấn Theo dõi trên danh sách"
    );
  } catch (err) {
    showOcSessionsError(err);
    syncNote("Lỗi kết nối backend — hãy kiểm tra server");
  }
}, 10000);

