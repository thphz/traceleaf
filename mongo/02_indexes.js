// 02_indexes.js — Tao 5 chi muc toi uu hoa truy van (P5).
// Spec: docs/ke-hoach-trien-khai-code.md §5.8 va Ke hoach chi tiet §4.5.
// Luu y AGENTS.md §10.2: tao index SAU khi da co du lieu de explain() before/after.
// Idempotent: createIndex tren MongoDB da co thi bo qua, khong tao lai.

(function () {
  print("[02_indexes] Bat dau tao 5 chi muc tren traces va spans...");

  // 1. Compound index traces: dashboard theo workspace, sap xep theo start_time giam dan
  db.traces.createIndex(
    { workspace_id: 1, start_time: -1 },
    { name: "idx_traces_workspace_start_desc" }
  );
  print("[02_indexes] (1/5) traces: { workspace_id: 1, start_time: -1 } -> OK");

  // 2. Index spans: tai lap cay trace theo thu tu thoi gian
  db.spans.createIndex(
    { trace_id: 1, start_time: 1 },
    { name: "idx_spans_trace_start_asc" }
  );
  print("[02_indexes] (2/5) spans: { trace_id: 1, start_time: 1 } -> OK");

  // 3. Partial index spans: chi index span co flag ao giac = true
  db.spans.createIndex(
    { "evaluations.hallucination.flag": 1, start_time: -1 },
    {
      name: "idx_spans_hallucination_partial",
      partialFilterExpression: { "evaluations.hallucination.flag": true }
    }
  );
  print("[02_indexes] (3/5) spans: { evaluations.hallucination.flag: 1, start_time: -1 } (partial flag=true) -> OK");

  // 4. Partial index spans: chi index span loi (status.code != "OK")
  // Luu y ky thuat: MongoDB partialFilterExpression khong ho tro $ne/$not,
  // nen voi schema validator status.code co enum ["OK", "ERROR", "CIRCUIT_OPEN"],
  // bieu dien tuong duong bang { $in: ["ERROR", "CIRCUIT_OPEN"] }
  db.spans.createIndex(
    { "status.code": 1, start_time: -1 },
    {
      name: "idx_spans_error_partial",
      partialFilterExpression: { "status.code": { $in: ["ERROR", "CIRCUIT_OPEN"] } }
    }
  );
  print("[02_indexes] (4/5) spans: { status.code: 1, start_time: -1 } (partial code in [ERROR, CIRCUIT_OPEN]) -> OK");

  // 5. TTL index spans: tu dong xoa sau 14 ngay (1209600s), CHI ap dung cho staging de tranh xoa production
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
