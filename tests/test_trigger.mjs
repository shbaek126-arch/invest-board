// 🚦 매수 검토 트리거와 검토·관찰 표시 화면 테스트 (2026-12-29 사용자 요청).   node --test tests/test_trigger.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";
let chromium = null;
try { ({ chromium } = createRequire(import.meta.url)("playwright")); } catch { /* 브라우저가 없는 곳에서는 건너뛰어요 */ }
const AT = new Date().toISOString(), src = { as_of_timestamp: AT, max_age_hours: 96, source_tier: "aggregator_api", source_url: "https://m.stock.naver.com/" };
const sig = (g, t, sign = 1) => ({ g, sign, k: "견본", t, why: "풀이예요.", count: true, ...src });
const it = (id, name, state, ok, o = {}) => ({ id, mk: "kr", code: id.slice(3), name, at: ["card"], state, label: { on: "매수 검토해 볼 만함", two: "한 묶음 더 필요", block: "먼저 풀어야 할 것" }[state], ok: { num: ok[0], news: ok[1], flow: ok[2] },
  sig: [sig("num", "매출 +30%"), sig("news", "12%짜리 공급계약"), sig("flow", "코스닥보다 강함")], block: [], care: [], unk: [], need: [], off: [{ when: "60일 평균 아래면", then: "꺼져요." }, { when: "이익이 줄면", then: "꺼져요." }], since: AT, say: "말", ...o });
const TRG = { updated: AT, ...src, rule: { grow: 10, deal: 5, news_days: 90, hot: 30 }, items: { "kr:000001": it("kr:000001", "견본전자", "on", [1, 1, 1]), "kr:000002": it("kr:000002", "새싹바이오", "two", [1, 0, 1], { need: [{ g: "news", t: "소식이 있어야 해요." }] }),
  "kr:000003": it("kr:000003", "막힌회사", "block", [1, 1, 1], { block: ["위험 공시: 견본"] }), "kr:000009": it("kr:000009", "남의종목", "on", [1, 1, 1]) }, log: [], missing: [] };
const card = (name, status) => ({ name, mk: "kr", code: "1", theme: "t", status, why: "까닭.", now: "지금.", buy_if: [], quit_if: [], log: [], t: AT, by: "x" });
const DATA = { "/trigger.json": TRG, "/review.json": { updated: AT, items: [], watch: [], hold: [], markets: {}, rules: [] }, "/review_ai.json": { updated: AT, themes: [], cards: { "kr:000001": card("견본전자", "검토"), "kr:000002": card("새싹바이오", "관찰"), "kr:000003": card("막힌회사", "관찰") } } };

test("트리거 상자·배지·자세히", { skip: chromium ? false : "playwright 없음", timeout: 90000 }, async () => {
  const types = { html: "text/html", js: "text/javascript", json: "application/json" };
  const server = createServer((q, res) => { const path = decodeURIComponent(q.url.split("?")[0]);
    try { const b = DATA[path] ? JSON.stringify(DATA[path]) : readFileSync(new URL(`../docs${path}`, import.meta.url)); res.setHeader("content-type", `${types[path.split(".").pop()] || "text/plain"}; charset=utf-8`); res.end(b); } catch { res.statusCode = 404; res.end(); } });
  await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
  const browser = await chromium.launch(), errors = [];
  const open = async (width) => { const p = await browser.newPage({ viewport: { width, height: 900 } }); p.setDefaultTimeout(10000); p.on("pageerror", (e) => errors.push(e.message));
    await p.addInitScript(() => { localStorage.setItem("abseen", "1"); }); await p.route(/^https?:\/\/(?!localhost)/, (r) => r.abort());
    await p.goto(`http://localhost:${server.address().port}/index.html`); await p.waitForSelector('[data-c="review"]', { state: "attached" }); await p.evaluate(() => document.querySelector('[data-c="review"]').click()); return p; };
  try {
    for (const w of [1500, 390]) { const p = await open(w); await p.waitForSelector("#rvw .tgc");
      const t = await p.innerText("#rvw .tgbox");
      assert.match(t, /견본전자.*검토.*매수 검토해 볼 만함.*이런 까닭이 함께 모여서 매수를 검토해 볼 만한 종목이에요.*이 표시가 꺼지는 때/s); assert.match(t, /사라는 말이 아니라/); assert.match(t, /새싹바이오.*관찰.*소식이 있어야 해요/s); assert.doesNotMatch(t, /남의종목/);
      assert.equal(await p.locator('.rvcard[data-rvi="kr:000003"] .tgb').count(), 0); assert.match(await p.innerText('.rvcard[data-rvi="kr:000002"] .tgb'), /트리거 2\/3/);
      assert.ok(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      await p.evaluate(() => document.querySelector('.rvcard[data-rvi="kr:000003"]').click()); await p.waitForSelector(".rvdet .tgd");
      assert.match(await p.innerText(".rvdet .tgd"), /먼저 풀어야 할 것.*위험 공시: 견본.*판단에 쓰는 법|판단에 쓰는 법.*위험 공시: 견본/s); await p.close(); }
    TRG.updated = "2026-01-01T00:00:00+09:00"; const p = await open(1500); await p.waitForSelector("#rvw .tgbox .wsay");
    assert.equal(await p.locator("#rvw .tgb").count(), 0, "묵은 자료는 배지를 끔"); assert.deepEqual(errors, []);
  } finally { await browser.close(); server.close(); }
});
