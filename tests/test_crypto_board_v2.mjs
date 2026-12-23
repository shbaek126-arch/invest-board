// 가상자산 가드레일 v2 테스트 (2026-12-21)
//   cd src && npm install && cd ..          # zod (비교 테스트용, 처음 한 번)
//   node --test tests/test_crypto_board_v2.mjs
// - 실행 판(src/lib/cryptoBoardV2.js)과 Zod 기준 명세(src/lib/cryptoBoardV2.zod.ts)가 같은 결과를 내는지
// - 워커(relay/worker.js)에 붙인 묶음이 실행 판과 글자까지 같은지
// - STALE_DATA_WARNING · CAP_BREACH_REBALANCE · media_summary 판정 제외 · PENDING_SOURCE 유지
// - D1 마이그레이션(실제 SQLite)과 /api/crypto-board 응답 키
// - 브리핑 문장이 음성 정규화(파이썬·화면 두 판)와 부딪히지 않는지
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { fileURLToPath, pathToFileURL } from "node:url";
import * as V2 from "../src/lib/cryptoBoardV2.js";

const ROOT = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const NOW = Date.parse("2026-12-21T00:00:00Z");
const iso = (h) => new Date(NOW - h * 3600e3).toISOString().replace(/\.\d+Z$/, "Z");
const obs = (o) => ({ asset: "XRP", layer: "value_capture", metric_key: "coupling_gap_pp", value: -3, unit: "pct", as_of_timestamp: iso(1), max_age_hours: 24, source_tier: "aggregator_api", source_url: "https://example.org/x", ...o });
const asset3 = (a, gap, sup, risk) => [
  obs({ asset: a, metric_key: "coupling_gap_pp", value: gap }),
  obs({ asset: a, metric_key: "net_supply_pressure_delta_pct", value: sup }),
  obs({ asset: a, metric_key: "regulatory_coupling_risk", value: risk, unit: "ratio" }),
];
const regime = { high_vol_weight_pct: 20, high_vol_cap_pct: 30, rebalance_band_pp: 2, cash_buffer_months: 8, min_cash_buffer_months: 6, rates_tightening: false };
const block = (src) => { const m = src.match(/\/\* CRYPTO-BOARD-V2-BEGIN \*\/[\s\S]*?\/\* CRYPTO-BOARD-V2-END \*\//); assert.ok(m, "CRYPTO-BOARD-V2 표시 없음"); return m[0]; };

test("워커 묶음 = src/lib/cryptoBoardV2.js", () => {
  assert.equal(block(fs.readFileSync(path.join(ROOT, "relay/worker.js"), "utf8")), block(fs.readFileSync(path.join(ROOT, "src/lib/cryptoBoardV2.js"), "utf8")));
});

test("v1 이름은 @deprecated 별칭만 (중복 정의 없음)", () => {
  assert.equal(V2.evaluateCryptoBoard, V2.evaluateCryptoBoardV2);
  assert.equal(V2.parseGuardrailState, V2.parseGuardrailStateV2);
  assert.equal(V2.parseMetricObservation, V2.parseMetricObservationV2);
  const ts = fs.readFileSync(path.join(ROOT, "src/lib/cryptoBoardV2.zod.ts"), "utf8");
  for (const n of ["MetricObservation", "GuardrailState", "evaluateCryptoBoard"]) assert.match(ts, new RegExp(`@deprecated[^\\n]*\\n export (const|type) ${n}\\b`.replace(" export", "export")));
});

// ---- Zod 기준 명세와 비교 ----
let Z = null;
try { Z = await import(pathToFileURL(path.join(ROOT, "src/lib/cryptoBoardV2.zod.ts"))); } catch (e) { Z = null; }
const zskip = Z ? false : "zod 또는 TypeScript 지우기(type stripping)가 없어서 건너뜀 — cd src && npm install";

function rnd(seed) { let s = seed >>> 0; return () => ((s = (s * 1664525 + 1013904223) >>> 0) / 2 ** 32); }
function randomState(r) {
  const pick = (a) => a[Math.floor(r() * a.length)];
  const n = (lo, hi) => Math.round((lo + r() * (hi - lo)) * 10) / 10;
  const s = {
    evaluated_at: pick(["2026-12-21T00:00:00Z", "2026-12-21T00:00:00.123Z"]),
    high_vol_weight_pct: n(0, 100),
    high_vol_cap_pct: n(0, 100),
    cash_buffer_months: n(0, 12),
    rates_tightening: r() < 0.4,
    stale_metrics_count: pick([0, 0, 0, 1, 3]),
    assets: Array.from({ length: pick([1, 2, 3]) }, () => ({ asset: pick(["XRP", "SOL", "XLM"]), net_supply_pressure_delta_pct: n(-5, 5), coupling_gap_pp: n(-20, 5), regulatory_coupling_risk: pick([n(0, 100), 70, 69.9]) })),
  };
  if (r() < 0.5) s.rebalance_band_pp = pick([0, 2, 5, 20]);
  if (r() < 0.5) s.min_cash_buffer_months = pick([0, 6, 9]);
  if (r() < 0.3) { // 틀린 값 하나 넣기 (검증 통과 여부도 같아야 함)
    const bad = pick([["evaluated_at", "2026-12-21T09:00:00+09:00"], ["evaluated_at", "2026-12-21"], ["high_vol_weight_pct", 101], ["cash_buffer_months", -1],
      ["rates_tightening", "yes"], ["stale_metrics_count", 1.5], ["stale_metrics_count", -1], ["rebalance_band_pp", 21], ["assets", []],
      ["assets", [{ asset: "BTC", net_supply_pressure_delta_pct: 0, coupling_gap_pp: 0, regulatory_coupling_risk: 0 }]],
      ["assets", [{ asset: "XRP", net_supply_pressure_delta_pct: 0, coupling_gap_pp: 0, regulatory_coupling_risk: 120 }]]]);
    s[bad[0]] = bad[1];
  }
  return s;
}
const run = (f, x) => { try { return { ok: true, v: f(x) }; } catch (e) { return { ok: false }; } };

test("판정 함수: Zod 원문과 결과가 같음 (임의 입력 3,000개)", { skip: zskip }, () => {
  const r = rnd(42); let valid = 0;
  for (let i = 0; i < 3000; i++) {
    const s = randomState(r), a = run(V2.evaluateCryptoBoardV2, s), b = run(Z.evaluateCryptoBoardV2, s);
    assert.equal(a.ok, b.ok, "검증 통과 여부 다름: " + JSON.stringify(s));
    if (a.ok) { valid++; assert.deepEqual(a.v, b.v, JSON.stringify(s)); }
  }
  assert.ok(valid > 1500, "통과 입력이 너무 적음 " + valid);
});

test("지표 스키마: Zod 원문과 통과·거절이 같음", { skip: zskip }, () => {
  const cases = [obs({}), obs({ asset: "BTC" }), obs({ layer: "x" }), obs({ metric_key: "" }), obs({ value: Infinity }), obs({ value: "1" }), obs({ unit: "pp" }),
    obs({ as_of_timestamp: "2026-12-20T10:00:00+09:00" }), obs({ as_of_timestamp: "2026-12-20" }), obs({ as_of_timestamp: "2026-12-20T10:00:00.5Z" }),
    obs({ max_age_hours: 0 }), obs({ max_age_hours: -1 }), obs({ source_tier: "blog" }), obs({ source_url: "not a url" }), obs({ source_url: "https://sec.gov/x" }), null, 3];
  for (const c of cases) assert.equal(run(V2.parseMetricObservationV2, c).ok, Z.MetricObservationV2Schema.safeParse(c).success, JSON.stringify(c));
  for (const h of [0, 23.9, 24.1, 1000]) { const o = obs({ as_of_timestamp: iso(h) }); assert.equal(V2.isObservationStale(o, NOW), Z.isObservationStale(o, NOW)); }
  assert.deepEqual(V2.CACHE_POLICY, Z.CACHE_POLICY);
});

// ---- 꼭 지켜야 할 판정 ----
test("STALE_DATA_WARNING: 만료 지표가 있으면 비중 확대 잠금", () => {
  const O = [...asset3("XRP", -3, 1, 20)];
  O[0].as_of_timestamp = iso(30); // 24시간 넘음
  const r = V2.buildCryptoBoardResponse({ state: regime, observations: O }, { nowMs: NOW });
  assert.ok(r.flags.includes("STALE_DATA_WARNING"));
  assert.equal(r.allow_weight_increase, false);
  assert.equal(r.verdict, "VERIFY_FURTHER");
  assert.equal(r.regime.stale_metrics_count, 1);
  // 입력값으로 만료 건수를 0 으로 낮출 수 없음
  const r2 = V2.buildCryptoBoardResponse({ state: { ...regime, stale_metrics_count: 0 }, observations: O }, { nowMs: NOW });
  assert.equal(r2.regime.stale_metrics_count, 1);
  const fresh = V2.buildCryptoBoardResponse({ state: regime, observations: asset3("XRP", -3, 1, 20) }, { nowMs: NOW });
  assert.deepEqual([fresh.verdict, fresh.allow_weight_increase], ["KEEP", true]);
});

test("CAP_BREACH_REBALANCE: 상한+밴드 초과만 (경계값 포함)", () => {
  const A = asset3("SOL", -3, 1, 20);
  const at = (w) => V2.buildCryptoBoardResponse({ state: { ...regime, high_vol_weight_pct: w }, observations: A }, { nowMs: NOW });
  assert.ok(!at(32).flags.includes("CAP_BREACH_REBALANCE"));
  const b = at(32.5);
  assert.ok(b.flags.includes("CAP_BREACH_REBALANCE"));
  assert.equal(b.verdict, "REVIEW_CAP");
  assert.equal(b.allow_weight_increase, false);
  assert.ok(b.reasons.some((x) => x.includes("상한+밴드(32%)")));
});

test("media_summary 는 판정에서 빠짐 (값·만료 모두)", () => {
  const media = asset3("XLM", -50, -5, 99).map((o) => ({ ...o, source_tier: "media_summary", as_of_timestamp: iso(500) }));
  const r = V2.buildCryptoBoardResponse({ state: regime, observations: [...asset3("XRP", -3, 1, 20), ...media] }, { nowMs: NOW });
  assert.deepEqual(r.assets.map((a) => a.asset), ["XRP"]);
  assert.equal(r.per_asset_decoupling_alert.XLM, false);
  assert.ok(!r.flags.includes("DECOUPLING_WIDENING"));
  assert.ok(!r.flags.includes("STALE_DATA_WARNING"), "언론 요약의 만료는 세지 않음");
  assert.equal(r.cache_meta.excluded_media_summary, 3);
  assert.deepEqual(r.cache_meta.missing_metrics.XLM, ["net_supply_pressure_delta_pct", "coupling_gap_pp", "regulatory_coupling_risk"]);
  // 언론 요약만 있으면 판정 불가
  const only = V2.buildCryptoBoardResponse({ state: regime, observations: media }, { nowMs: NOW });
  assert.equal(only.verdict, null); assert.equal(only.error, "NO_ELIGIBLE_ASSET_METRICS"); assert.equal(only.allow_weight_increase, false);
  assert.equal(V2.CACHE_POLICY.media_summary.eligible_for_verdict, false);
});

test("PENDING_SOURCE: 근거 확정 전에는 임계치 없음", () => {
  const k = V2.killCriteriaStatus();
  for (const a of ["XRP", "SOL", "XLM"]) {
    assert.equal(k[a].status, "PENDING_SOURCE");
    assert.deepEqual(k[a].criteria.map((c) => c.id), ["regulatory_legal", "stablecoin_onchain_value_transfer", "supply_unlock_validator_fee"]);
    for (const c of k[a].criteria) { assert.equal(c.status, "PENDING_SOURCE"); assert.equal(c.threshold, null); }
  }
  const good = { threshold: "예시", source_url: "https://example.org/q", source_tier: "primary_filing_onchain", as_of_timestamp: "2026-12-20T00:00:00Z" };
  const bad = [{ ...good, source_url: null }, { ...good, threshold: null }, { ...good, source_tier: "media_summary" }, { ...good, as_of_timestamp: "어제" }];
  for (const b of bad) assert.equal(V2.killCriteriaStatus({ XRP: { regulatory_legal: b } }).XRP.criteria[0].status, "PENDING_SOURCE", JSON.stringify(b));
  const one = V2.killCriteriaStatus({ XRP: { regulatory_legal: good } }).XRP;
  assert.equal(one.criteria[0].status, "SOURCED");
  assert.equal(one.status, "PENDING_SOURCE", "한 항목이라도 남으면 코인 전체는 PENDING_SOURCE");
  const r = V2.buildCryptoBoardResponse({ state: regime, observations: asset3("XRP", -3, 1, 20) }, { nowMs: NOW });
  assert.equal(r.kill_criteria_status.SOL.status, "PENDING_SOURCE");
});

test("규제 이벤트: GENIUS 는 기관별 단계 분리, CLARITY 는 D-day 없는 재추진 트랙", () => {
  const E = V2.regulatoryEvents(NOW), g = E.find((e) => e.id === "GENIUS"), c = E.find((e) => e.id === "CLARITY");
  assert.equal(g.date, "2027-01-18"); assert.equal(g.d_day, 28); assert.equal(g.d_day_label, "D-28");
  const st = Object.fromEntries(g.agencies.map((a) => [a.agency, a.stage]));
  assert.equal(st.OCC, "FINAL"); assert.equal(st.FDIC, "FINAL"); assert.equal(st["연준(Fed)"], "PROPOSED_OR_REVIEW");
  assert.equal(g.agency_rules_mixed, true);
  for (const a of g.agencies) assert.match(a.source_url, /^https:\/\//);
  assert.equal(c.kind, "LEGISLATIVE_RESET"); assert.equal(c.date, null); assert.equal(c.d_day, null);
  assert.deepEqual(V2.CAUSAL_CHAIN, ["거시·유동성", "규제(GENIUS·CLARITY)", "스테이블코인 우위", "가치 포착 단절", "주체/토크노믹스", "수급", "가드레일"]);
});

test("입력 검증: 틀린 레짐·지표는 명시적 에러", () => {
  assert.throws(() => V2.buildCryptoBoardResponse({ state: { ...regime, high_vol_weight_pct: 120 }, observations: [] }, { nowMs: NOW }), (e) => e.name === "CryptoBoardValidationError" && e.issues[0].path === "high_vol_weight_pct");
  assert.throws(() => V2.buildCryptoBoardResponse({ state: regime, observations: [obs({ source_url: "x" })] }, { nowMs: NOW }), (e) => e.schema === "MetricObservationV2Schema");
});

// ---- D1(실제 SQLite) + 워커 /api/crypto-board ----
const KEYS = ["flags", "verdict", "reasons", "per_asset_decoupling_alert", "allow_weight_increase", "kill_criteria_status", "cache_meta"];
async function loadWorker() {
  const src = fs.readFileSync(path.join(ROOT, "relay/worker.js"), "utf8") + "\nexport { handleCryptoBoard };\n";
  const f = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "cbw-")), "worker.mjs");
  fs.writeFileSync(f, src);
  return import(pathToFileURL(f));
}
function fakeKV() { const m = new Map(); return { m, async get(k, t) { const v = m.get(k); return v == null ? null : t === "json" ? JSON.parse(v) : v; }, async put(k, v) { m.set(k, v); }, async delete(k) { m.delete(k); } }; }
async function fakeD1() {
  const { DatabaseSync } = await import("node:sqlite");
  const db = new DatabaseSync(":memory:");
  db.exec(fs.readFileSync(path.join(ROOT, "relay/migrations/0001_crypto_metrics.sql"), "utf8"));
  const stmt = (sql, args = []) => ({ bind: (...a) => stmt(sql, a), all: async () => ({ results: db.prepare(sql).all(...args) }), run: () => db.prepare(sql).run(...args) });
  return { db, prepare: (sql) => stmt(sql), batch: async (L) => L.map((s) => s.run()) };
}
const req = (method, body) => new Request("https://w.example/api/crypto-board", { method, headers: { "Content-Type": "application/json", Origin: "https://w.example" }, body: body ? JSON.stringify(body) : undefined });

test("D1 마이그레이션 + /api/crypto-board 응답 키", async () => {
  let sqlite = true; try { await import("node:sqlite"); } catch { sqlite = false; }
  const W = await loadWorker();
  const env = { USERS: fakeKV(), CRYPTO_DB: sqlite ? await fakeD1() : null };
  if (sqlite) {
    const idx = env.CRYPTO_DB.db.prepare("SELECT name FROM sqlite_master WHERE type='index' AND name='idx_crypto_metrics_lookup'").all();
    assert.equal(idx.length, 1);
  }
  globalThis.fetch = async () => new Response("", { status: 404 }); // 수집기 파일 없이
  // 1) 처음: 레짐 입력 없음
  let r = await W.handleCryptoBoard(req("GET"), env, "u1", false), j = await r.json();
  assert.equal(r.status, 200); assert.equal(j.error, "NO_STATE");
  for (const k of KEYS) assert.ok(k in j, k);
  // 2) 틀린 입력 → 400
  r = await W.handleCryptoBoard(req("POST", { state: { ...regime, rates_tightening: "yes" } }), env, "u1", false);
  assert.equal(r.status, 400); assert.equal((await r.json()).schema, "GuardrailStateV2Schema");
  r = await W.handleCryptoBoard(req("POST", { observations: [obs({ unit: "pp" })] }), env, "u1", false);
  assert.equal(r.status, 400);
  // 3) 일반 사용자는 지표 저장 불가
  r = await W.handleCryptoBoard(req("POST", { observations: asset3("XRP", -3, 1, 20), save: true }), env, "u1", false);
  assert.equal(r.status, sqlite ? 403 : 403);
  // 4) 내 레짐 저장(KV, 사람마다) + 관리자 지표 저장(D1)
  r = await W.handleCryptoBoard(req("POST", { state: regime, save: true }), env, "u1", false);
  assert.equal(r.status, 200);
  assert.deepEqual(JSON.parse(env.USERS.m.get("cbstate:u1")), regime);
  if (!sqlite) return;
  const fresh = (o) => ({ ...o, as_of_timestamp: new Date(Date.now() - 3600e3).toISOString().replace(/\.\d+Z$/, "Z") });
  r = await W.handleCryptoBoard(req("POST", { observations: [...asset3("XRP", -12, 1, 20), ...asset3("SOL", -3, 2, 30)].map(fresh), save: true }), env, "admin", true);
  assert.equal(r.status, 200);
  // 보관 기간 지난 언론 요약은 지워짐
  env.CRYPTO_DB.db.prepare("INSERT INTO crypto_metrics VALUES ('XLM','legislation','x','media_summary','2020-01-01T00:00:00Z',1,'pct','https://e.org',24)").run();
  await W.handleCryptoBoard(req("POST", { observations: asset3("XLM", -1, 1, 10).map(fresh), save: true }), env, "admin", true);
  assert.equal(env.CRYPTO_DB.db.prepare("SELECT COUNT(*) n FROM crypto_metrics WHERE source_tier='media_summary'").get().n, 0);
  r = await W.handleCryptoBoard(req("GET"), env, "u1", false); j = await r.json();
  for (const k of KEYS) assert.ok(k in j, k);
  assert.equal(j.ok, true);
  assert.deepEqual(j.assets.map((a) => a.asset), ["XRP", "SOL", "XLM"]);
  assert.equal(j.per_asset_decoupling_alert.XRP, true);
  assert.equal(j.cache_meta.d1_bound, true);
  assert.equal(j.cache_meta.kv_ttl_seconds, 3600); // aggregator_api
  const again = await (await W.handleCryptoBoard(req("GET"), env, "u1", false)).json();
  assert.equal(again.cache_meta.kv_hit, true);
  // 다른 사람은 내 레짐을 못 봄
  assert.equal((await (await W.handleCryptoBoard(req("GET"), env, "u2", false)).json()).error, "NO_STATE");
  console.log("샘플 응답 키:", Object.keys(j).join(", "));
});

test("수집기 파일(crypto_obs.json) → D1: 틀린 줄은 건너뛰고, 규제 위험이 없으면 판정하지 않음", async () => {
  let sqlite = true; try { await import("node:sqlite"); } catch { sqlite = false; }
  const W = await loadWorker(), real = globalThis.fetch;
  const at = new Date(Date.now() - 3600e3).toISOString().replace(/\.\d+Z$/, "Z");
  const rows = [...["XRP", "SOL", "XLM"].flatMap((a) => asset3(a, -3, 1, 20).slice(0, 2)), obs({ unit: "pp" })].map((o) => ({ ...o, as_of_timestamp: at, stage: 3 }));
  globalThis.fetch = async (u) => (String(u).includes("/data/docs/crypto_obs.json") ? Response.json({ observations: rows }) : new Response("", { status: 404 }));
  try {
    const env = { USERS: fakeKV(), CRYPTO_DB: sqlite ? await fakeD1() : null };
    env.USERS.m.set("cbstate:u1", JSON.stringify(regime));
    const j = await (await W.handleCryptoBoard(req("GET"), env, "u1", false)).json();
    assert.equal(j.cache_meta.synced, 6); assert.equal(j.cache_meta.observations_total, 6);
    assert.equal(j.verdict, null); assert.equal(j.allow_weight_increase, false);
    assert.deepEqual(j.cache_meta.missing_metrics.XRP, ["regulatory_coupling_risk"]);
    if (sqlite) assert.equal(env.CRYPTO_DB.db.prepare("SELECT COUNT(*) n FROM crypto_metrics").get().n, 6);
    const none = await (await W.handleCryptoBoard(req("GET"), { USERS: env.USERS }, "u1", false)).json();
    assert.equal(none.cache_meta.kv_hit, sqlite);
    const nod1 = await (await W.handleCryptoBoard(req("GET"), { USERS: fakeKV() }, "u1", false)).json();
    assert.equal(nod1.cache_meta.observations_total, 6);
  } finally { globalThis.fetch = real; }
});

// ---- 브리핑 문장 ↔ 음성 정규화 ----
test("브리핑 문장: media_summary 없음, 0건→영건·%p·티커 읽기와 충돌 없음", () => {
  const r = V2.buildCryptoBoardResponse({ state: { ...regime, high_vol_weight_pct: 40, cash_buffer_months: 3 }, observations: [...asset3("XRP", -12.5, -1.2, 72), ...asset3("XLM", 2, 0.4, 10), ...asset3("SOL", -3, 1, 20).map((o) => ({ ...o, source_tier: "media_summary" }))] }, { nowMs: NOW });
  const lines = V2.cryptoBoardBriefingLines(r);
  const text = lines.join(" ");
  assert.ok(!/SOL/.test(text), "언론 요약으로만 있는 SOL 수치가 들어가면 안 됨");
  assert.ok(!/media|summary|STALE|_/.test(text));
  assert.match(text, /0건이에요/);
  // 파이썬(서버 mp3) 정규화
  const py = execFileSync("python3", ["-c", "import sys,json;sys.path.insert(0,'collector');from ttsnorm import speak;print(json.dumps([speak(x) for x in json.load(sys.stdin)],ensure_ascii=False))"], { cwd: ROOT, input: JSON.stringify(lines) }).toString();
  const P = JSON.parse(py).join(" ");
  // 화면(index.html) 정규화
  const html = fs.readFileSync(path.join(ROOT, "docs/index.html"), "utf8");
  const m = html.match(/\/\* TTSNORM-BEGIN[\s\S]*?\/\* TTSNORM-END \*\//);
  const lex = JSON.parse(fs.readFileSync(path.join(ROOT, "docs/tts_lexicon.json"), "utf8"));
  const J = new Function("lex", "L", m[0] + "\nttsLexSet(lex);return L.map(normalizeKoreanTTS);")(lex, lines).join(" ");
  for (const [name, t] of [["python", P], ["js", J]]) {
    assert.match(t, /영건/, name); assert.ok(!/공건/.test(t), name);
    assert.match(t, /퍼센트포인트/, name);
    assert.match(t, /엑스알피/, name); assert.match(t, /스텔라루멘/, name);
    assert.ok(!/%|XRP|XLM|\bp\b/.test(t), name + ": " + t);
  }
  console.log("음성(파이썬):", P);
});

test("브리핑 프롬프트에 같은 인과 사슬이 들어 있음", () => {
  const py = fs.readFileSync(path.join(ROOT, "collector/briefing.py"), "utf8");
  assert.ok(py.includes(V2.CAUSAL_CHAIN.join(" → ")), "briefing.py EXTRA 의 인과 사슬이 CAUSAL_CHAIN 과 다름");
  assert.match(py, /CLARITY 는 확정 시행 D-day 가 아니라 입법 재추진\(리셋\)/);
});

test("D-day 는 한국 날짜 기준 (자정 전후)", () => {
  const at = (u) => V2.regulatoryEvents(Date.parse(u)).find((e) => e.id === "GENIUS");
  assert.equal(at("2026-12-20T14:59:59Z").d_day, 29); // 한국 12-20 23:59
  assert.equal(at("2026-12-20T15:00:00Z").d_day, 28); // 한국 12-21 00:00
  assert.equal(at("2026-12-21T14:59:59Z").d_day, 28); // 한국 12-21 23:59
  assert.equal(at("2027-01-17T15:00:00Z").d_day_label, "D-day"); // 한국 01-18 00:00
  assert.equal(at("2027-01-18T15:00:00Z").d_day_label, "D+1");
  assert.equal(at("2026-12-21T00:00:00Z").d_day_basis, "KST");
});

test("briefing_lines: 내부 상태 낱말이 읽히지 않음 (화면 재생 경로 sbPieces 와 같은 정규화)", () => {
  for (const r of [V2.buildCryptoBoardResponse({ state: null, observations: [] }, { nowMs: NOW }),
    V2.buildCryptoBoardResponse({ state: regime, observations: asset3("XRP", -12, 1, 80) }, { nowMs: NOW })]) {
    const t = V2.cryptoBoardBriefingLines(r).join(" ");
    assert.ok(!/PENDING|SOURCED|STALE|CAP_BREACH|REVIEW_CAP|VERIFY_FURTHER|KEEP|media_summary|aggregator|primary_filing|_/.test(t), t);
  }
  const html = fs.readFileSync(path.join(ROOT, "docs/index.html"), "utf8");
  assert.match(html, /function sbPieces\(lines\)\{[^\n]*normalizeKoreanTTS\(l\)/, "sbPieces 가 정규화를 거쳐야 함");
  assert.match(html, /sbAudio\(CYG\.briefing_lines\)/, "가드레일 🔊 는 sbAudio(정규화 경로)로 재생");
});

test("판정 불가여도 저장한 레짐 값은 돌려줌 (화면이 입력 칸을 다시 비우지 않게)", () => {
  const r = V2.buildCryptoBoardResponse({ state: regime, observations: asset3("XRP", -3, 1, 20).filter((o) => o.metric_key !== "regulatory_coupling_risk") }, { nowMs: NOW });
  assert.equal(r.error, "NO_ELIGIBLE_ASSET_METRICS"); assert.equal(r.verdict, null); assert.equal(r.allow_weight_increase, false);
  assert.equal(r.regime.high_vol_cap_pct, 30); assert.equal(r.regime.stale_metrics_count, 0);
  assert.ok(!/\.\./.test(V2.cryptoBoardBriefingLines(r).join(" ")), "마침표 두 번 없음");
});
