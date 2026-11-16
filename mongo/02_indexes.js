// 02_indexes.js — Tạo 5 chỉ mục tối ưu hóa truy vấn (P5).
// Spec: docs/ke-hoach-trien-khai-code.md §5.8 và Kế hoạch chi tiết §4.5.
// Lưu ý AGENTS.md §10.2: tạo index SAU khi đã có dữ liệu để explain() before/after.
// Idempotent: createIndex trên MongoDB đã có thì bỏ qua, không tạo lại.

(function () {
  print("[02_indexes] Bat dau tao 5 chi muc tren traces va spans...");

  // 1. Compound index traces: dashboard theo workspace, sắp xếp theo start_time giảm dần
  db.traces.createIndex(
    { workspace_id: 1, start_time: -1 },
    { name: "idx_traces_workspace_start_desc" }
  );
  print("[02_indexes] (1/5) traces: { workspace_id: 1, start_time: -1 } -> OK");

  // 2. Index spans: tái lập cây trace theo thứ tự thời gian
  db.spans.createIndex(
    { trace_id: 1, start_time: 1 },
    { name: "idx_spans_trace_start_asc" }
  );
  print("[02_indexes] (2/5) spans: { trace_id: 1, start_time: 1 } -> OK");

  // 3. Partial index spans: chỉ index span có flag ảo giác = true
  db.spans.createIndex(
    { "evaluations.hallucination.flag": 1, start_time: -1 },
    {
      name: "idx_spans_hallucination_partial",
      partialFilterExpression: { "evaluations.hallucination.flag": true }
    }
  );
  print("[02_indexes] (3/5) spans: { evaluations.hallucination.flag: 1, start_time: -1 } (partial flag=true) -> OK");

  // 4. Partial index spans: chỉ index span lỗi (status.code != "OK")
  // Lưu ý kỹ thuật: MongoDB partialFilterExpression không hỗ trợ $ne/$not,
  // nên với schema validator status.code có enum ["OK", "ERROR", "CIRCUIT_OPEN"],
  // biểu diễn tương đương bằng { $in: ["ERROR", "CIRCUIT_OPEN"] }
  db.spans.createIndex(
    { "status.code": 1, start_time: -1 },
    {
      name: "idx_spans_error_partial",
      partialFilterExpression: { "status.code": { $in: ["ERROR", "CIRCUIT_OPEN"] } }
    }
  );
  print("[02_indexes] (4/5) spans: { status.code: 1, start_time: -1 } (partial code in [ERROR, CIRCUIT_OPEN]) -> OK");

  // 5. TTL index spans: tự động xóa sau 14 ngày (1209600s), CHỈ áp dụng cho staging để tránh xóa production
  db.spans.createIndex(
    { created_at: 1 },
    {
      name: "idx_spans_staging_ttl_14d",
      expireAfterSeconds: 1209600,
      partialFilterExpression: { tags: "staging" }
    }
  );
  print("[02_indexes] (5/5) spans: { created_at: 1 } (TTL 14d, partial tags=staging) -> OK");

  print("[02_indexes] Hoan tat tao 5 chi muc.");
})();
