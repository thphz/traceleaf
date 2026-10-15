// 03_seed.js — Seed du lieu nen (P1): bang gia 2 ky + budget + 1 trace banking tinh.
// Spec: docs/ke-hoach-trien-khai-code.md §5.3. Chay sau 01_collections.js.
// Idempotent: pricing/budget deleteMany toan collection; trace/span chi xoa dung seed _id.

(function () {
  // --- 1. model_pricing: 2 ky gia, nguyen van §5.3 ---
  // Nhan q2/q3 la ky noi bo (khong theo quy duong lich) — giu nguyen, dung doi.
  db.model_pricing.deleteMany({});
  db.model_pricing.insertMany([
    { _id: "price_openai_gpt4o_q2", provider: "openai",
      model_pattern: "^gpt-4o-2024-08-06$",
      effective_from: ISODate("2026-07-01"), effective_to: ISODate("2026-10-01"),
      unit: "USD_PER_1M_TOKENS",
      rates: { uncached_input: 3.00, cache_read_input: 1.50, cache_write_input: 3.75,
               standard_output: 12.00, reasoning_output: 12.00 } },
    { _id: "price_openai_gpt4o_q3", provider: "openai",
      model_pattern: "^gpt-4o-2024-08-06$",
      effective_from: ISODate("2026-10-01"), effective_to: null,
      unit: "USD_PER_1M_TOKENS",
      rates: { uncached_input: 2.50, cache_read_input: 1.25, cache_write_input: 2.50,
               standard_output: 10.00, reasoning_output: 10.00 } },
    // P2b: gia cong bo z.ai cho glm-5.3-flash (tra ngay 12/10/2026,
    // https://docs.z.ai/guides/overview/pricing — USD/1M):
    // input 0.15, cached 0.03, output 0.50; cache_write = uncached (API khong tach),
    // reasoning = output (tinh nhu output). effective_from = ngay tra gia.
    { _id: "price_zai_glm53flash_202610", provider: "zai",
      model_pattern: "glm-5\\.3-flash",
      effective_from: ISODate("2026-10-12"), effective_to: null,
      unit: "USD_PER_1M_TOKENS",
      rates: { uncached_input: 0.15, cache_read_input: 0.03, cache_write_input: 0.15,
               standard_output: 0.50, reasoning_output: 0.50 } },
    // Seed OR 15/10/2026: gia kenh OpenRouter (GET https://openrouter.ai/api/v1/models,
    // don vi goc USD/token -> x1M; source + ngay fetch luu kem de truy vet kenh thanh toan).
    // Truong API khong cong bo thi gia dinh theo tien le P2b va GHI RO tai day:
    // cache_write = uncached, reasoning = standard_output.
    // Hieu luc tu 15/10 tro di (lookup lay ban effective_from moi nhat khi trung pattern,
    // vd glm-5.3-flash tu 15/10 se dung gia OR thay vi gia z.ai 12/10 — dung ban chat gia dong).
    { _id: "price_or_deepseek_v41flash_202610", provider: "openrouter",
      model_pattern: "^deepseek/deepseek-v4\\.1-flash$",
      effective_from: ISODate("2026-10-15"), effective_to: null,
      unit: "USD_PER_1M_TOKENS", source: "openrouter /api/v1/models 2026-10-15",
      rates: { uncached_input: 0.01584, cache_read_input: 0.0054, cache_write_input: 0.01584,
               standard_output: 0.891, reasoning_output: 0.891 } },
    { _id: "price_or_musespark13_202610", provider: "openrouter",
      model_pattern: "muse-spark-1\\.3-contributor",
      effective_from: ISODate("2026-10-15"), effective_to: null,
      unit: "USD_PER_1M_TOKENS", source: "openrouter /api/v1/models 2026-10-15",
      rates: { uncached_input: 0.10, cache_read_input: 0.002, cache_write_input: 0.10,
               standard_output: 0.20, reasoning_output: 0.20 } },
    { _id: "price_or_gemini38flash_202610", provider: "openrouter",
      model_pattern: "gemini-3\\.8-flash",
      effective_from: ISODate("2026-10-15"), effective_to: null,
      unit: "USD_PER_1M_TOKENS", source: "openrouter /api/v1/models 2026-10-15",
      rates: { uncached_input: 0.75, cache_read_input: 0.075, cache_write_input: 0.0416667,
               standard_output: 3.75, reasoning_output: 3.75 } },
    { _id: "price_or_glm53flash_202610", provider: "openrouter",
      model_pattern: "glm-5\\.3-flash",
      effective_from: ISODate("2026-10-15"), effective_to: null,
      unit: "USD_PER_1M_TOKENS", source: "openrouter /api/v1/models 2026-10-15",
      rates: { uncached_input: 0.036, cache_read_input: 0.01125, cache_write_input: 0.036,
               standard_output: 0.90, reasoning_output: 0.90 } }
  ]);
  print("[03] model_pricing: " + db.model_pricing.countDocuments({}) + " docs (ky vong 7: 2 gpt-4o + 1 glm z.ai + 4 openrouter).");

  // --- 2. budgets: doc env neu co, fallback 5.0 / [0.5,0.8,1.0] ---
  const budgetLimit = parseFloat(process.env.BUDGET_LIMIT_USD || "5.0");
  const thresholds = process.env.ALERT_THRESHOLDS
    ? process.env.ALERT_THRESHOLDS.split(",").map((s) => parseFloat(s.trim()))
    : [0.5, 0.8, 1.0];
  db.budgets.deleteMany({});
  db.budgets.insertOne({
    workspace_id: "ws_banking",
    budget_limit_usd: budgetLimit,
    current_spend_usd: 0,
    cycle_start: null,
    cycle_end: null,
    alert_thresholds: thresholds,
    triggered: [],
    circuit_breaker_open: false
  });
  print("[03] budgets: workspace ws_banking, limit " + budgetLimit);

  // --- 3. Trace tinh banking (portfolio 889) theo JSON mau chuong 4 file nghien cuu ---
  // Quyet dinh da chot: cost_usd=null cho P3 tinh; evaluations chi {status:"pending"} cho P4b cham;
  // totals=0 giu bat bien tong sau P3; workspace_id="ws_banking" de khop budget seed.
  const TRACE_ID = "tr_seed_banking";
  const ROOT_ID = "sp_seed_banking_root";
  const LLM_ID = "sp_seed_banking_llm";
  const T0 = ISODate("2026-10-06T08:15:30.000Z");

  db.traces.deleteMany({ _id: TRACE_ID });
  db.spans.deleteMany({ _id: { $in: [ROOT_ID, LLM_ID] } });

  db.traces.insertOne({
    _id: TRACE_ID,
    workspace_id: "ws_banking",
    project_id: "wealth_management_agent",
    conversation_id: "conv_4455667788",
    session_id: "sess_9988771122",
    user_id: "usr_banking_1092",
    start_time: T0,
    end_time: ISODate("2026-10-06T08:15:34.820Z"),
    duration_ms: NumberInt(4820),
    status: "success",
    root_span_id: ROOT_ID,
    total_tokens: {
      input: NumberInt(0), output: NumberInt(0), cache_read: NumberInt(0),
      cache_write: NumberInt(0), reasoning: NumberInt(0)
    },
    total_cost_usd: 0.0,
    has_error: false,
    has_hallucination: false,
    tags: ["production", "vip_customer"],
    created_at: T0
  });

  db.spans.insertMany([
    {
      _id: ROOT_ID,
      trace_id: TRACE_ID,
      parent_span_id: null,
      name: "invoke_agent",
      span_kind: "AGENT",
      operation_name: "invoke_agent",
      start_time: T0,
      end_time: ISODate("2026-10-06T08:15:34.820Z"),
      duration_ms: NumberInt(4820),
      cost_usd: null,
      evaluations: { status: "pending" },
      status: { code: "OK" },
      tags: ["production", "vip_customer"],
      created_at: T0
    },
    {
      _id: LLM_ID,
      trace_id: TRACE_ID,
      parent_span_id: ROOT_ID,
      name: "chat gpt-4o",
      span_kind: "LLM",
      operation_name: "chat",
      provider: "openai",
      start_time: ISODate("2026-10-06T08:15:31.100Z"),
      end_time: ISODate("2026-10-06T08:15:33.750Z"),
      duration_ms: NumberInt(2650),
      latency_metrics: { ttft_ms: NumberInt(285), total_ms: NumberInt(2650) },
      model_config: {
        request_model: "gpt-4o-2024-08-06",
        response_model: "gpt-4o-2024-08-06",
        temperature: 0.1,
        top_p: 0.95,
        max_tokens: NumberInt(1500)
      },
      // Case C1: input 2100 / cache_read 1536 / output 420 -> P3 tinh ra 0.00753 USD voi gia Q3
      usage: {
        input_tokens: NumberInt(2100),
        output_tokens: NumberInt(420),
        cache_read_tokens: NumberInt(1536),
        cache_write_tokens: NumberInt(0),
        reasoning_tokens: NumberInt(0)
      },
      cost_usd: null,
      io: {
        input: {
          messages: [
            { role: "system", content: "You are a professional financial assistant." },
            { role: "user", content: "Analyze the liquidity ratio for client portfolio 889." }
          ]
        },
        output: {
          finish_reasons: ["stop"],
          content: "Client portfolio 889 maintains an optimal quick ratio of 1.45.",
          tool_calls: []
        }
      },
      evaluations: { status: "pending" },
      status: { code: "OK" },
      tags: ["production", "vip_customer"],
      created_at: ISODate("2026-10-06T08:15:31.100Z")
    }
  ]);
  print("[03] trace tinh: 1 trace + " + db.spans.countDocuments({ trace_id: TRACE_ID }) + " spans (ky vong 2).");
})();
