// 🌱 보드 종목 늘리기 화면 테스트 (2026-12-31 사용자 요청).   node --test tests/test_grow.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";
let chromium = null;
try { ({ chromium } = createRequire(import.meta.url)("playwright")); } catch { /* 브라우저가 없는 곳에서는 건너뛰어요 */ }
const AT = new Date().toISOString(), DAY = AT.slice(0, 10);
const st = { min: { dart_min: 162, whobuys_min: 4, perf_min: 6 }, miss: {}, size: {} };
const items = { "kr:000001": { n: "처음회사", since: DAY, why: "first" }, "kr:000002": { n: "저절로회사", since: DAY, why: "auto" }, "us:AB": { n: "에이비", since: DAY, why: "grow", note: "발굴 조건 가운데 2개가 모자라요: ROE, 부채비율" } };
for (let i = 10; i < 21; i++) items[`kr:0000${i}`] = { n: `더한회사${i}`, since: DAY, why: "grow", note: "시가총액 21,255억 원" };
const GROW = { updated: AT, max_age_hours: 216, cap: 600, step: 10, limit: { dart_min: 300, miss_pp: 3 }, state: "on", items, bad: {}, out: [{ d: DAY, id: "kr:000099", n: "멈춘회사", why: "거래정지가 두 주 연속 확인됨" }], log: [{ week: DAY, at: AT, add: ["us:AB"], auto: 1, out: [], total: 14, stop: [], us: "2026-12-17", ...st }] };
const DISC = { updated: AT, funnel: { kr: [], us: [] }, passed: [], near: [], hold: [], markets: {}, changes: [], rules: [] };
const own = (code, name, tags) => ({ code, name, mk: "kr", tags, major: [], major_pct: 30 });
const DATA = { "/grow.json": GROW, "/discover.json": DISC, "/ownership.json": { updated: AT, n_kr: 2, n_us: 0, items: [own("000010", "더한회사10", ["늘림"]), own("000002", "저절로회사", ["유지"])] } };

test("보드 종목 늘리기 상자와 종목 묶음", { skip: chromium ? false : "playwright 없음", timeout: 90000 }, async () => {
  const types = { html: "text/html", js: "text/javascript", json: "application/json" };
  const server = createServer((q, res) => { const path = decodeURIComponent(q.url.split("?")[0]);
    try { if (DATA[path] === null) throw 0; /* 못 받은 때: 폴더에 받아 둔 진짜 자료도 쓰지 않아요 */ const b = DATA[path] ? JSON.stringify(DATA[path]) : readFileSync(new URL(`../docs${path}`, import.meta.url)); res.setHeader("content-type", `${types[path.split(".").pop()] || "text/plain"}; charset=utf-8`); res.end(b); } catch { res.statusCode = 404; res.end(); } });
  await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
  const browser = await chromium.launch(), errors = [];
  const open = async (width, c) => { const p = await browser.newPage({ viewport: { width, height: 900 } }); p.setDefaultTimeout(10000); p.on("pageerror", (e) => errors.push(e.message));
    await p.addInitScript(() => { localStorage.setItem("abseen", "1"); }); await p.route(/^https?:\/\/(?!localhost)/, (r) => r.abort());
    await p.goto(`http://localhost:${server.address().port}/index.html`); await p.waitForSelector(`[data-c="${c}"]`, { state: "attached" }); await p.evaluate((c) => document.querySelector(`[data-c="${c}"]`).click(), c); return p; };
  try {
    for (const w of [1500, 390]) { const p = await open(w, "discover"); await p.waitForSelector("#dsc .gwb");
      assert.equal(await p.locator("#dsc .gwb").getAttribute("open"), null, "평소에는 접혀 있음");
      await p.locator("#dsc .gwb > summary").click(); const t = await p.innerText("#dsc .gwb");
      assert.match(t, /지금 14곳 · 목표 600곳/); assert.match(t, /추천 종목이라는 뜻은 아니에요/); assert.match(t, /저절로 들어온 1곳도 10곳 안에/); assert.match(t, /하루 162분/);
      assert.match(t, /나스닥의 기관·내부자 자료를 2026-12-17 뒤로 받지 못해서/); assert.match(t, /그 앞에 더한 종목 2곳/); assert.match(t, /보드에서 뺀 종목 1곳/); assert.doesNotMatch(t, /처음회사|저절로회사|undefined|NaN/);
      assert.equal(await p.locator("#dsc .gwb > table tbody tr").count(), 10);
      assert.ok(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      if (process.env.SHOT) await p.locator("#dsc .gwb").screenshot({ path: `${process.env.SHOT}/grow-${w}.png` });
      await p.close(); }
    const o = await open(1500, "own"); await o.waitForSelector('[data-otag="늘림"]'); await o.locator('[data-otag="늘림"]').click();
    assert.match(await o.innerText("#own .otab"), /더한회사10/); assert.doesNotMatch(await o.innerText("#own .otab"), /저절로회사/);
    await o.locator('[data-otag="전체"]').click(); assert.match(await o.innerText("#own .otab"), /저절로회사/); await o.close();
    Object.assign(GROW, { state: "paused" }); Object.assign(GROW.log[0], { add: [], stop: ["공시 자료를 모으는 데 하루 310분이 걸려요(기준 300분)."] });
    const p = await open(1500, "discover"); await p.waitForSelector("#dsc .gwb[open]"); const t = await p.innerText("#dsc .gwb");
    assert.match(t, /잠시 멈춤/); assert.match(t, /이번 주에는 종목을 더하지 않았어요.*310분.*다음 일요일/s); await p.close();
    DATA["/grow.json"] = null; const q = await open(1500, "discover"); await q.waitForFunction(() => /기록을 못 받았어요/.test(document.querySelector("#dsc").innerText)); await q.close();
    assert.deepEqual(errors, []);
  } finally { await browser.close(); server.close(); }
});
