// Agent Ops: bo sung an toan; khong reset du lieu hay doi validator hien co.
(function () {
  for (const name of ["tasks", "llm_calls", "routing_decisions"]) {
    if (!db.getCollectionNames().includes(name)) db.createCollection(name);
  }
  for (const field of ["created_at", "status", "project"]) {
    db.tasks.createIndex({ [field]: 1 });
  }
  for (const field of ["task_id", "at", "agent"]) {
    db.llm_calls.createIndex({ [field]: 1 });
  }
  // TODO(Vinh): real USD_PER_1M_TOKENS rates; these are placeholders for "equivalent cost"
  for (const [provider, model_pattern] of [
    ["openai", "^gpt-6\\.1-sol"],
    ["google", "^gemini-3\\.8-flash"],
    ["anthropic", "^claude-"]
  ]) {
    db.model_pricing.updateOne({ provider, model_pattern }, { $setOnInsert: {
      provider, model_pattern,
      effective_from: ISODate("2026-01-01"), effective_to: null,
      unit: "USD_PER_1M_TOKENS",
      source: "FAKE PLACEHOLDER — equivalent cost only; TODO(Vinh)",
      rates: { uncached_input: 123.45, cache_read_input: 12.345,
               cache_write_input: 123.45, standard_output: 678.90, reasoning_output: 678.90 }
    } }, { upsert: true });
  }
})();
