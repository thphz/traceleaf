// trace_tree.js — Aggregation & format tái lập cây trace và spans (P5).
// Spec: docs/ke-hoach-trien-khai-code.md §5.7 và Kế hoạch chi tiết §4.5.
// Nhận trace_id từ tham số hoặc mặc định lấy trace mới nhất / trace seed.
// Ước lượng depth phân cấp theo parent_span_id và in cây ra màn hình.

(function () {
  // Lấy trace_id từ biến toàn cục TRACE_ID hoặc lấy trace đầu tiên có trong db
  let targetTraceId = typeof TRACE_ID !== "undefined" ? TRACE_ID : null;

  if (!targetTraceId) {
    const firstTrace = db.traces.findOne({}, { _id: 1, start_time: 1 });
    if (!firstTrace) {
      print("[trace_tree] Khong tim thay trace nao trong db.traces.");
      return;
    }
    targetTraceId = firstTrace._id;
  }

  print(`=== TRACE TREE: ${targetTraceId} ===`);

  const traceDoc = db.traces.findOne({ _id: targetTraceId });
  if (traceDoc) {
    print(`Trace: ${traceDoc._id} | Workspace: ${traceDoc.workspace_id} | Status: ${traceDoc.status} | Cost: ${traceDoc.total_cost_usd} USD | Duration: ${traceDoc.duration_ms}ms`);
  }

  // Pipeline lấy toàn bộ spans của trace, sắp xếp theo start_time tăng dần
  const pipeline = [
    {
      $match: {
        trace_id: targetTraceId
      }
    },
    {
      $sort: {
        start_time: 1
      }
    },
    {
      $project: {
        _id: 1,
        parent_span_id: 1,
        name: 1,
        span_kind: 1,
        operation_name: 1,
        start_time: 1,
        duration_ms: 1,
        cost_usd: 1,
        "status.code": 1,
        "evaluations.status": 1,
        "evaluations.hallucination": 1
      }
    }
  ];

  const spans = db.spans.aggregate(pipeline).toArray();
  print(`Total spans: ${spans.length}`);

  // Tính độ sâu (depth) phân cấp dựa trên parent_span_id
  const spanMap = {};
  spans.forEach(s => {
    spanMap[s._id] = s;
  });

  function getDepth(span) {
    let depth = 0;
    let curr = span;
    while (curr && curr.parent_span_id && spanMap[curr.parent_span_id]) {
      depth++;
      curr = spanMap[curr.parent_span_id];
      if (depth > 20) break; // chong loop vo han
    }
    return depth;
  }

  spans.forEach(s => {
    const depth = getDepth(s);
    const indent = "  ".repeat(depth);
    const kindTag = `[${s.span_kind}]`;
    const statusCode = s.status ? s.status.code : "OK";
    const statusTag = statusCode !== "OK" ? `(${statusCode})` : "";
    const halTag = (s.evaluations && s.evaluations.hallucination && s.evaluations.hallucination.flag) ? "[!HALLUCINATION]" : "";
    print(`${indent}- ${kindTag} ${s._id} (${s.name || s.operation_name}) ${s.duration_ms}ms ${s.cost_usd != null ? s.cost_usd + ' USD' : ''} ${statusTag} ${halTag}`);
  });

  print("=== JSON SPANS ===");
  printjson(spans);
})();
