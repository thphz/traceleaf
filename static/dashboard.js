/* TraceLeaf Dashboard — vanilla JS, fetch JSON + SSE realtime. */
"use strict";
const $ = (id) => document.getElementById(id);
const fmt$ = (n) => (n == null ? "-" : Number(n).toFixed(5));
const fmtT = (iso) => { if (!iso) return "-"; const d = new Date(iso); return d.toLocaleString("vi-VN"); };
function pill(text, kind) { return `<span class="pill ${kind}">${text}</span>`; }
function statusPill(s) {
  if (s === "OK" || s === "success") return pill(s, "ok");
  if (s === "CIRCUIT_OPEN" || s === "circuit_open") return pill(s, "bad");
  return pill(s || "-", "warn");
}
function flagPill(f) { return f == null ? "-" : (f ? pill("hallucination", "bad") : pill("bình thường", "ok")); }

// --- Dieu huong tabs ---
$("nav").addEventListener("click", (e) => {
  const b = e.target.closest("button"); if (!b) return;
  document.querySelectorAll(".nav button").forEach((x) => x.classList.remove("active"));
  b.classList.add("active");
  document.querySelectorAll(".page").forEach((p) => p.classList.remove("active"));
  $("page-" + b.dataset.page).classList.add("active");
  loadPage(b.dataset.page);
});
$("theme").addEventListener("click", () => {
  const dark = document.documentElement.dataset.theme !== "dark";
  document.documentElement.dataset.theme = dark ? "dark" : "";
  localStorage.setItem("tl-theme", dark ? "dark" : "");
  $("theme").textContent = dark ? "Chế độ sáng" : "Chế độ tối";
});
if (localStorage.getItem("tl-theme") === "dark") { document.documentElement.dataset.theme = "dark"; $("theme").textContent = "Chế độ sáng"; }
$("drawerClose").addEventListener("click", () => $("drawer").classList.remove("open"));
function openDrawer(html) { $("drawerBody").innerHTML = html; $("drawer").classList.add("open"); }

// --- Overview ---
async function loadOverview() {
  const o = await (await fetch("/api/overview")).json();
  const c = o.counts, b = o.budget;
  $("kpis").innerHTML = [
    ["Traces", c.traces, ""], ["Spans", c.spans, ""],
    ["Pending", c.pending, ""], ["Completed", c.completed, ""],
    ["Trace ảo giác", c.hallucination_traces, ""], ["Alerts", c.alerts, ""],
  ].map(([t, v, s]) => `<div class="card kpi"><h3>${t}</h3><b>${v}</b> <small>${s}</small></div>`).join("");
  const pct = Math.min(100, b.ratio * 100);
  $("budgetBox").innerHTML = `<b class="num">${b.spend_usd} / ${b.limit_usd} USD (${pct.toFixed(1)}%)</b>
    <div class="bar"><div style="width:${pct}%"></div></div>
    <p>Mốc đã bắn: ${(b.triggered || []).join(", ") || "chưa có"} · Breaker: ${b.breaker_open ? pill("OPEN", "bad") : pill("đóng", "ok")}</p>`;
  $("topBox").innerHTML = `<table><thead><tr><th>Trace</th><th>Workspace</th><th class="n">Cost USD</th><th>Status</th></tr></thead><tbody>` +
    o.top_traces.map((t) => `<tr data-trace="${t._id}"><td class="mono">${t._id}</td><td>${t.workspace_id || ""}</td><td class="n num">${fmt$(t.total_cost_usd)}</td><td>${statusPill(t.status)}</td></tr>`).join("") + `</tbody></table>`;
  $("alertsBox").innerHTML = `<table><thead><tr><th>Mức</th><th class="n">Tỉ lệ</th><th>Thời điểm</th><th>Nội dung</th></tr></thead><tbody>` +
    (o.recent_alerts.map((a) => `<tr><td>${pill(a.level, a.level === "CIRCUIT_BREAKER" ? "bad" : "warn")}</td><td class="n num">${a.ratio}</td><td>${fmtT(a.at)}</td><td>${a.message || ""}</td></tr>`).join("") || `<tr><td colspan="4"><div class="empty">Chưa có cảnh báo — chạy demo để sinh dữ liệu.</div></td></tr>`) + `</tbody></table>`;
  document.querySelectorAll("#topBox tr[data-trace]").forEach((r) => r.addEventListener("click", () => openTrace(r.dataset.trace)));
}

// --- Traces ---
async function loadTraces() {
  const p = new URLSearchParams({ workspace: $("fWorkspace").value, tag: $("fTag").value, status: $("fStatus").value, limit: 50 });
  const rows = await (await fetch("/api/traces?" + p)).json();
  $("traceBox").innerHTML = rows.length ? `<table><thead><tr><th>Trace</th><th>Workspace</th><th class="n">Cost</th><th>Status</th><th>Ảo giác</th><th>Bắt đầu</th></tr></thead><tbody>` +
    rows.map((t) => `<tr data-trace="${t._id}"><td class="mono">${t._id}</td><td>${t.workspace_id || ""}</td><td class="n num">${fmt$(t.total_cost_usd)}</td><td>${statusPill(t.status)}</td><td>${flagPill(t.has_hallucination)}</td><td>${fmtT(t.start_time)}</td></tr>`).join("") + `</tbody></table>`
    : `<div class="empty">Không có trace — kiểm tra bộ lọc hoặc chạy demo.</div>`;
  document.querySelectorAll("#traceBox tr[data-trace]").forEach((r) => r.addEventListener("click", () => openTrace(r.dataset.trace)));
}
$("fGo").addEventListener("click", loadTraces);
async function openTrace(id) {
  const d = await (await fetch("/api/trace/" + encodeURIComponent(id))).json();
  if (d.error) { openDrawer(`<p>${d.error}</p>`); return; }
  const tree = d.spans.map((s) => {
    const ind = "&nbsp;&nbsp;".repeat(s._depth || 0);
    const flag = s.evaluations && s.evaluations.hallucination && s.evaluations.hallucination.flag ? " ⚑" : "";
    return `<div>${ind}[${s.span_kind}] <a href="#" data-span="${s._id}">${s._id}</a> ${s.duration_ms}ms ${s.cost_usd != null ? s.cost_usd + " USD" : ""}${flag}</div>`;
  }).join("");
  openDrawer(`<h2 class="mono">${d.trace._id}</h2><p>${statusPill(d.trace.status)} · <span class="num">${fmt$(d.trace.total_cost_usd)} USD</span> · ${d.spans.length} spans</p><div class="tree">${tree}</div><h2>JSON trace</h2><pre>${JSON.stringify(d.trace, null, 1).slice(0, 2000)}</pre>`);
  document.querySelectorAll("#drawerBody a[data-span]").forEach((a) => a.addEventListener("click", async (e) => {
    e.preventDefault();
    const s = d.spans.find((x) => x._id === a.dataset.span);
    openDrawer(`<h2 class="mono">${s._id}</h2><pre>${JSON.stringify(s, null, 1).slice(0, 4000)}</pre>`);
  }));
}

// --- Hallucinations + review ---
async function loadHal() {
  const rows = await (await fetch("/api/hallucinations?limit=50")).json();
  $("halBox").innerHTML = rows.length ? `<table><thead><tr><th>Span</th><th class="n">Score</th><th>Judge</th><th>Review</th><th></th></tr></thead><tbody>` +
    rows.map((s) => {
      const h = s.evaluations.hallucination || {};
      const rv = (s.evaluations.reviewed || {}).verdict || "-";
      return `<tr><td class="mono">${s._id}<br><small>${(s.io && s.io.output && s.io.output.content || "").slice(0, 90)}</small></td><td class="n num">${h.score}</td><td><small>${(s.evaluations.judge_rationale || "-").slice(0, 120)}</small></td><td>${rv}</td><td><button class="btn" data-ok="${s._id}">Đúng</button> <button class="btn" data-no="${s._id}">Sai</button></td></tr>`;
    }).join("") + `</tbody></table>` : `<div class="empty">Không có span bị gắn cờ.</div>`;
  document.querySelectorAll("#halBox [data-ok]").forEach((b) => b.addEventListener("click", () => review(b.dataset.ok, "confirmed")));
  document.querySelectorAll("#halBox [data-no]").forEach((b) => b.addEventListener("click", () => review(b.dataset.no, "dismissed")));
}
async function review(span_id, verdict) {
  if (!confirm(`Xác nhận đánh dấu "${verdict}" cho ${span_id}?`)) return;
  const r = await fetch("/api/review", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ span_id, verdict }) });
  if (!r.ok) alert("Lỗi: " + (await r.json()).error);
  loadHal();
}

// --- Budget page ---
async function loadBudget() {
  const [budgets, alerts, rep] = await Promise.all([
    (await fetch("/api/budgets")).json(), (await fetch("/api/alerts?limit=50")).json(), (await fetch("/api/report")).json(),
  ]);
  $("budgetPage").innerHTML = budgets.map((b) => {
    const pct = Math.min(100, (b.current_spend_usd / b.budget_limit_usd) * 100);
    return `<div class="card"><h3>${b.workspace_id}</h3><b class="num">${b.current_spend_usd} / ${b.budget_limit_usd} USD</b>
      <div class="bar"><div style="width:${pct}%"></div></div>
      <p>Mốc: ${(b.triggered || []).join(", ") || "chưa có"} · Breaker: ${b.circuit_breaker_open ? pill("OPEN", "bad") : pill("đóng", "ok")}
      ${b.circuit_breaker_open ? ` <button class="btn danger" id="brReset">Mở lại breaker</button>` : ""}</p></div>`;
  }).join("");
  const rb = $("brReset");
  if (rb) rb.addEventListener("click", async () => {
    if (!confirm("Mở lại circuit breaker cho ws_banking?")) return;
    const r = await fetch("/api/breaker/reset", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ workspace: "ws_banking" }) });
    if (!r.ok) alert("Lỗi: " + (await r.json()).error); else loadBudget();
  });
  $("alertsPage").innerHTML = `<table><thead><tr><th>Mức</th><th>Workspace</th><th class="n">Tỉ lệ</th><th>Thời điểm</th><th>Nội dung</th></tr></thead><tbody>` +
    alerts.map((a) => `<tr><td>${pill(a.level, "warn")}</td><td>${a.workspace_id}</td><td class="n num">${a.ratio}</td><td>${fmtT(a.at)}</td><td>${a.message || a.reason || ""}</td></tr>`).join("") + `</tbody></table>`;
  window._report = rep;
}

// --- Pricing + calculator ---
function spanCost(u, r) {
  const tU = u.input - u.cache_read;
  return ((tU * r.uncached_input + u.cache_read * r.cache_read_input + (u.cache_write || 0) * r.cache_write_input + u.output * r.standard_output + (u.reasoning || 0) * r.reasoning_output) / 1e6);
}
async function loadPricing() {
  const rows = await (await fetch("/api/pricing")).json();
  $("pricingBox").innerHTML = `<table><thead><tr><th>ID</th><th>Provider</th><th>Pattern</th><th>Hiệu lực</th><th class="n">Uncached</th><th class="n">Cache đọc</th><th class="n">Output</th></tr></thead><tbody>` +
    rows.map((p) => `<tr><td class="mono">${p._id}</td><td>${p.provider}</td><td class="mono">${p.model_pattern}</td><td>${(p.effective_from || "").slice(0, 10)} → ${p.effective_to ? p.effective_to.slice(0, 10) : "∞"}</td><td class="n num">${p.rates.uncached_input}</td><td class="n num">${p.rates.cache_read_input}</td><td class="n num">${p.rates.standard_output}</td></tr>`).join("") + `</tbody></table>`;
  const q3 = rows.find((p) => p._id === "price_openai_gpt4o_q3");
  if (q3) {
    const c = spanCost({ input: 2100, cache_read: 1536, output: 420, cache_write: 0, reasoning: 0 }, q3.rates);
    $("calcBox").innerHTML = `Case C1 với giá Q3: <b class="num">${c.toFixed(5)} USD</b> (kỳ vọng 0.00753) — ${Math.abs(c - 0.00753) < 1e-5 ? pill("KHỚP", "ok") : pill("LỆCH", "bad")}`;
  }
}

// --- Realtime SSE: trang dang mo tu tai khi DB thay doi (debounce 2s) ---
let _rtTimer = null;
function activePage() {
  const b = document.querySelector(".nav button.active");
  return b ? b.dataset.page : "overview";
}
function refreshActive() {
  if ($("drawer").classList.contains("open")) return;
  loadPage(activePage());
}
function connectSSE() {
  const es = new EventSource("/api/events");
  es.onopen = () => { $("live").className = "live on"; $("live").querySelector("span").textContent = "realtime: trực tiếp"; };
  es.onerror = () => { $("live").className = "live"; $("live").querySelector("span").textContent = "realtime: đang nối lại…"; };
  const kick = () => { if (_rtTimer) return; _rtTimer = setTimeout(() => { _rtTimer = null; refreshActive(); }, 2000); };
  es.addEventListener("span", kick);
  es.addEventListener("tick", kick);
}
function loadPage(p) {
  ({ overview: loadOverview, traces: loadTraces, hal: loadHal, budget: loadBudget, pricing: loadPricing, live: loadLive })[p]();
}

// --- Live: bat session OpenCode dang chay ---
async function loadLive() {
  let st;
  try { st = await (await fetch("/api/oc/status")).json(); }
  catch { st = { reachable: false, error: "không nối được backend" }; }
  $("ocStatus").innerHTML = st.reachable
    ? `Server: ${pill("trực tuyến", "ok")} · ${st.sessions} sessions · Auth: ${st.auth_configured ? "đã cấu hình" : "chưa (OPENCODE_SERVER_PASSWORD)"}`
    : `<div class="empty">Chưa nối được OpenCode server (${st.error || ""}). Hãy chạy <span class="mono">opencode serve</span> rồi đặt OPENCODE_SERVER_PASSWORD trước khi mở dashboard.</div>`;
  if (!st.reachable) { $("ocSessions").innerHTML = ""; return; }
  renderOcSessions(await (await fetch("/api/oc/sessions")).json());
}
let _ocSig = "";
function renderOcSessions(rows) {
  window._ocRows = rows;
  const sig = rows.map((s) => s.id + ":" + s.updated).join("|");
  if (sig === _ocSig && $("ocSessions").dataset.rendered) return;
  _ocSig = sig;
  $("ocSessions").dataset.rendered = "1";
  $("ocSessions").innerHTML = `<table><thead><tr><th>Session</th><th>Tiêu đề</th><th>Model</th><th class="n">Cost</th><th>Cập nhật</th><th></th></tr></thead><tbody>` +
    rows.map((s) => `<tr><td class="mono">${String(s.id).slice(0, 18)}…</td><td>${(s.title || "").slice(0, 50)}</td><td class="mono">${s.model || ""}</td><td class="n num">${s.cost == null ? "-" : Number(s.cost).toFixed(5)}</td><td>${s.updated ? new Date(s.updated).toLocaleString("vi-VN") : "-"}</td><td>${ocTracked[s.id] ? pill("đang theo dõi", "info") : (s.tracked ? pill("đã theo dõi", "info") : `<button class="btn primary" data-track="${s.id}">Theo dõi</button>`)}</td></tr>`).join("") + `</tbody></table>`;
  document.querySelectorAll("#ocSessions [data-track]").forEach((b) => b.addEventListener("click", () => trackSession(b.dataset.track)));
}
let ocTracked = {};
try { ocTracked = JSON.parse(localStorage.getItem("tl-tracked") || "{}"); } catch { ocTracked = {}; }
function saveTracked() { try { localStorage.setItem("tl-tracked", JSON.stringify(ocTracked)); } catch {} }
function syncNote(t) { const el = $("ocSync"); if (el) el.textContent = t; }
async function trackSession(id, quiet) {
  if (!quiet) $("ocResult").innerHTML = `<div class="empty">Đang ingest + chấm ${id}…</div>`;
  const r = await fetch("/api/oc/ingest", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ session_id: id }) });
  const d = await r.json();
  if (!r.ok) {
    if (!quiet) $("ocResult").innerHTML = `<div class="empty">Lỗi: ${d.error}</div>`;
    else syncNote("ingest lỗi: " + d.error);
    return;
  }
  const rows = window._ocRows || [];
  const row = rows.find((s) => s.id === id);
  ocTracked[id] = { trace_id: d.trace_id, updated: row ? row.updated : Date.now() };
  saveTracked();
  renderTrackResult(d);
}
function renderTrackResult(d) {
  $("ocResult").innerHTML = `<div class="card"><h3 class="mono">${d.trace_id}</h3>
    <p>Spans: <b class="num">${d.spans}</b> (${d.llm} LLM + ${d.tool} TOOL) · Tính được: <b class="num">${Number(d.computed_cost_usd).toFixed(5)} USD</b> · OpenCode báo: <b class="num">${d.reported_cost_usd} USD</b> · Worker xử lý: <b class="num">${d.worker_processed}</b> · Cờ ảo giác: <b class="num">${d.hallucination_flags}</b></p>
    <p>Giá khớp: <b class="num">${d.priced_spans}/${d.llm}</b> span LLM${(d.unpriced_models && d.unpriced_models.length) ? ` · Thiếu giá: <span class="mono">${d.unpriced_models.join(", ")}</span>` : " · đủ giá"}</p>
    <p><button class="btn" id="ocOpen">Mở cây trace</button> <button class="btn" id="ocReload">Tải lại danh sách</button></p></div>`;
  $("ocOpen").addEventListener("click", () => openTrace(d.trace_id));
  $("ocReload").addEventListener("click", loadLive);
}
loadOverview(); connectSSE();
setInterval(() => { if (document.querySelector("#page-overview").classList.contains("active")) loadOverview(); }, 10000);
// Tu dong ingest lai session dang theo doi khi co message moi (so sanh updated)
setInterval(async () => {
  if (!document.querySelector("#page-live").classList.contains("active")) return;
  if ($("ocAuto") && !$("ocAuto").checked) { syncNote("tự động cập nhật: tắt"); return; }
  const ids = Object.keys(ocTracked);
  if (!ids.length) { syncNote("chưa theo dõi session nào — nhấn Theo dõi"); return; }
  let rows;
  try { rows = await (await fetch("/api/oc/sessions")).json(); }
  catch { syncNote("lỗi nối server OpenCode — kiểm tra opencode serve + password"); return; }
  if (rows.error) { syncNote("lỗi: " + rows.error); return; }
  renderOcSessions(rows);
  let dirty = false;
  for (const s of rows) {
    const t = ocTracked[s.id];
    if (t && s.updated && s.updated > t.updated) {
      syncNote("phát hiện message mới, đang ingest " + String(s.id).slice(0, 12) + "…");
      await trackSession(s.id, true);
      dirty = true;
      break;
    }
  }
  if (!dirty) syncNote("đồng bộ xong " + new Date().toLocaleTimeString("vi-VN") + " — không có gì mới");
}, 10000);
