// 00_reset.js — Xóa sạch database (P1).
// Chạy đầu tiên trong chuỗi 00 -> 01 -> 03. Idempotent: chạy N lần vẫn OK.
(function () {
  const name = db.getName();
  db.dropDatabase();
  print(`[00_reset] da drop database '${name}'. Chay tiep 01_collections.js.`);
})();
