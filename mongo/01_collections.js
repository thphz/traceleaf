// 01_collections.js — Tạo 4 collections + validator $jsonSchema (P1).
// Spec: docs/ke-hoach-trien-khai-code.md §5.2 (bản strict). Không tạo alerts, không tạo index (index = P5).
// Chạy sau 00_reset.js, trước 03_seed.js. Idempotent: có rồi thì collMod lại validator.

function ensureCollection(name, validator) {
  const exists = db.getCollectionNames().includes(name);
  if (!exists) {
    // validationAction khai tường minh (mặc định MongoDB đã là error)
    db.createCollection(name, { validator: validator, validationLevel: "strict", validationAction: "error" });
    print(`[01] created '${name}' + validator strict.`);
  } else {
    db.runCommand({ collMod: name, validator: validator, validationLevel: "strict", validationAction: "error" });
    print(`[01] '${name}' da ton tai — da collMod lai validator strict.`);
  }
}

// --- spans: validator gốc §5.2; "status.code" dot-notation không hợp lệ trong $jsonSchema -> nhúng thành object status.properties.code ---
const spansValidator = {
  $jsonSchema: {
    required: ["_id", "trace_id", "span_kind", "operation_name", "start_time", "status"],
    properties: {
      trace_id: { bsonType: "string" },
      parent_span_id: { bsonType: ["string", "null"] },
      span_kind: { enum: ["LLM", "AGENT", "TOOL", "CHAIN", "RETRIEVER", "EMBEDDING"] },
      operation_name: { enum: ["invoke_agent", "chat", "retrieval", "execute_tool"] },
      start_time: { bsonType: "date" },
      end_time: { bsonType: "date" },
      duration_ms: { bsonType: "int", minimum: 0 },
      provider: { bsonType: "string" },
      model_config: { bsonType: "object" },
      latency_metrics: { bsonType: "object" },
      // usage KHÔNG bắt buộc ở top-level: RETRIEVER/TOOL/AGENT span không có usage
      usage: {
        bsonType: "object",
        required: ["input_tokens", "output_tokens"],
        properties: {
          input_tokens: { bsonType: "int", minimum: 0 },
          output_tokens: { bsonType: "int", minimum: 0 },
          cache_read_tokens: { bsonType: "int", minimum: 0 },
          cache_write_tokens: { bsonType: "int", minimum: 0 },
          reasoning_tokens: { bsonType: "int", minimum: 0 }
        }
      },
      // Nhận int: mongosh parse 0 thành int32 khi debug; production Python ghi float
      cost_usd: { bsonType: ["double", "int", "null"] },
      io: { bsonType: "object" },
      evaluations: { bsonType: "object" },
      status: {
        bsonType: "object",
        required: ["code"],
        properties: {
          code: { enum: ["OK", "ERROR", "CIRCUIT_OPEN"] }
        }
      },
      tags: { bsonType: "array", items: { bsonType: "string" } },
      created_at: { bsonType: "date" }
    }
  }
};

// --- traces: required theo §5.2; properties theo bảng §4.1 Kế hoạch chi tiết ---
const tracesValidator = {
  $jsonSchema: {
    required: ["workspace_id", "start_time", "status", "total_cost_usd"],
    properties: {
      workspace_id: { bsonType: "string" },
      project_id: { bsonType: "string" },
      conversation_id: { bsonType: "string" },
      session_id: { bsonType: "string" },
      user_id: { bsonType: "string" },
      start_time: { bsonType: "date" },
      end_time: { bsonType: "date" },
      duration_ms: { bsonType: "int", minimum: 0 },
      status: { bsonType: "string" },
      root_span_id: { bsonType: "string" },
      total_tokens: {
        bsonType: "object",
        properties: {
          input: { bsonType: "int", minimum: 0 },
          output: { bsonType: "int", minimum: 0 },
          cache_read: { bsonType: "int", minimum: 0 },
          cache_write: { bsonType: "int", minimum: 0 },
          reasoning: { bsonType: "int", minimum: 0 }
        }
      },
      total_cost_usd: { bsonType: ["double", "int"] },
      has_error: { bsonType: "bool" },
      has_hallucination: { bsonType: "bool" },
      tags: { bsonType: "array", items: { bsonType: "string" } },
      created_at: { bsonType: "date" }
    }
  }
};

// --- model_pricing: required theo §5.2; rates 5 trường double ---
const pricingValidator = {
  $jsonSchema: {
    required: ["provider", "model_pattern", "effective_from", "rates"],
    properties: {
      provider: { bsonType: "string" },
      model_pattern: { bsonType: "string" },
      effective_from: { bsonType: "date" },
      effective_to: { bsonType: ["date", "null"] },
      unit: { enum: ["USD_PER_1M_TOKENS"] },
      rates: {
        bsonType: "object",
        required: ["uncached_input", "cache_read_input", "cache_write_input", "standard_output", "reasoning_output"],
        // "number" = alias double/int/long/decimal: mongosh parse 3.00/12.00 thành int32,
        // giữ seed nguyên văn §5.3 mà vẫn pass validator
        properties: {
          uncached_input: { bsonType: "number" },
          cache_read_input: { bsonType: "number" },
          cache_write_input: { bsonType: "number" },
          standard_output: { bsonType: "number" },
          reasoning_output: { bsonType: "number" }
        }
      }
    }
  }
};

// --- budgets: required theo §5.2; thêm alert_thresholds/cycle theo bảng §4.1 ---
const budgetsValidator = {
  $jsonSchema: {
    required: ["workspace_id", "budget_limit_usd", "current_spend_usd"],
    properties: {
      workspace_id: { bsonType: "string" },
      budget_limit_usd: { bsonType: ["double", "int"] },
      current_spend_usd: { bsonType: ["double", "int"] },
      cycle_start: { bsonType: ["date", "null"] },
      cycle_end: { bsonType: ["date", "null"] },
      alert_thresholds: { bsonType: "array", items: { bsonType: ["double", "int"] } },
      triggered: { bsonType: "array" },
      circuit_breaker_open: { bsonType: "bool" }
    }
  }
};

ensureCollection("spans", spansValidator);
ensureCollection("traces", tracesValidator);
ensureCollection("model_pricing", pricingValidator);
ensureCollection("budgets", budgetsValidator);

print("[01] xong 4 collections (spans, traces, model_pricing, budgets). Khong tao alerts/index.");
