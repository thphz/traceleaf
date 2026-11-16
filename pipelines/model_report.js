// model_report.js — Aggregation pipeline báo cáo tổng hợp hiệu năng và kinh tế học LLM (P5).
// Spec: docs/ke-hoach-trien-khai-code.md §5.7 và docs/LLM Observability Voi MongoDB.md §"Tổng hợp Số liệu Báo cáo".
// Sử dụng $percentile approximate (t-digest) trên MongoDB 7.0+ để tính P50/P95/P99 duration và TTFT.
// Lưu ý: printjson kết quả và tự động ghi file results/model_report.sample.json.

(function () {
  const pipeline = [
    {
      $match: {
        span_kind: "LLM"
      }
    },
    {
      $group: {
        _id: "$model_config.response_model",
        total_calls: { $sum: 1 },
        total_cost_usd: { $sum: "$cost_usd" },
        total_input_tokens: { $sum: "$usage.input_tokens" },
        total_output_tokens: { $sum: "$usage.output_tokens" },
        cached_tokens_saved: { $sum: "$usage.cache_read_tokens" },
        latency_percentiles: {
          $percentile: {
            input: "$duration_ms",
            p: [0.50, 0.95, 0.99],
            method: "approximate"
          }
        },
        ttft_percentiles: {
          $percentile: {
            input: "$latency_metrics.ttft_ms",
            p: [0.50, 0.95, 0.99],
            method: "approximate"
          }
        }
      }
    },
    {
      $project: {
        model: "$_id",
        _id: 0,
        total_calls: 1,
        total_cost_usd: { $round: ["$total_cost_usd", 4] },
        total_input_tokens: 1,
        total_output_tokens: 1,
        cached_tokens_saved: 1,
        latency_p50_ms: { $arrayElemAt: ["$latency_percentiles", 0] },
        latency_p95_ms: { $arrayElemAt: ["$latency_percentiles", 1] },
        latency_p99_ms: { $arrayElemAt: ["$latency_percentiles", 2] },
        ttft_p50_ms: { $arrayElemAt: ["$ttft_percentiles", 0] },
        ttft_p95_ms: { $arrayElemAt: ["$ttft_percentiles", 1] },
        ttft_p99_ms: { $arrayElemAt: ["$ttft_percentiles", 2] }
      }
    },
    {
      $sort: { total_cost_usd: -1 }
    }
  ];

  const results = db.spans.aggregate(pipeline).toArray();
  print("=== MODEL PERFORMANCE & COST REPORT (P5 Aggregation) ===");
  printjson(results);

  // Ghi kết quả ra results/model_report.sample.json nếu có fs (mongosh)
  try {
    if (typeof fs !== "undefined" && fs.writeFileSync) {
      fs.writeFileSync("results/model_report.sample.json", JSON.stringify(results, null, 2), "utf8");
      print("[model_report] Da luu results/model_report.sample.json");
    }
  } catch (err) {
    // fs không khả dụng trong một số môi trường shell
  }
})();
