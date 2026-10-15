// 00_reset.js — Xoa sach database (P1).
// Chay dau tien trong chuoi 00 -> 01 -> 03. Idempotent: chay N lan van OK.
(function () {
  const name = db.getName();
  db.dropDatabase();
  print(`[00_reset] da drop database '${name}'. Chay tiep 01_collections.js.`);
})();
