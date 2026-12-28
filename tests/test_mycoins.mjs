// ⭐ 내가 관심있는 코인 8종 화면 회귀 테스트 (2026-12-27 사용자 요청).   node --test tests/test_mycoins.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";

let chromium = null;
try { ({ chromium } = createRequire(import.meta.url)("playwright")); } catch { /* 브라우저가 없는 곳에서는 건너뛰어요 */ }
const NOW = "2026-12-27T03:00:00Z", old = "2026-12-20T03:00:00Z";
const row = (id, s, n, r, more = {}) => ({ id, s, n, r, p: 10 + r, h1: 1, d1: 1, d7: 1, d30: 1, mc: 1e9, v: 1e8, ath: -10, sp: [1, 50, 99], ...more });
const it = (id, s, n, r, more) => [id, { ...row(id, s, n, r), d90: 1, d180: 2, d365: 3, news1: 1, news7: 2, kinds: {}, heads: [], up: true, as_of_timestamp: NOW, max_age_hours: 2, ...more }];
const BASE = [["bitcoin", "BTC", "비트코인"], ["ethereum", "ETH", "이더리움"], ["ripple", "XRP", "XRP"], ["solana", "SOL", "솔라나"]];
const DATA = {
  "/crypto.json": { updated: NOW, coins: [...BASE.map(([i, s, n], k) => row(i, s, n, k + 1)), row("tron", "TRX", "TRON", 8)], core: [], news: [], days: {}, kr: { px: {}, names: { DOGE: "도지코인" }, top: [], up: [], down: [], events: [], warn: [], caution: [] }, summary: { lines: [], signals: [] }, sources: {}, errors: {} },
  "/coin_pool.json": { updated: NOW, errors: {}, items: Object.fromEntries([...BASE.map(([i, s, n], k) => it(i, s, n, k + 1)), it("dogecoin", "DOGE", "도지코인", 14, { warn: true, as_of_timestamp: old })]) },
  "/coin_index.json": { updated: NOW, rows: [...BASE.map(([i, s, n], k) => [i, s, i, n, k + 1]), ["dogecoin", "DOGE", "Dogecoin", "도지코인", 14], ["doge-fake", "DOGE", "Doge Fake", "", 900], ["stellar", "XLM", "Stellar", "스텔라루멘", 21], ...Array.from({ length: 9 }, (_, i) => ["test-" + i, "TST" + i, "Test Coin " + i, "", 100 + i])] },
};

test("넣기·빼기·되돌리기·8종 한도·아이디마다 따로", { skip: chromium ? false : "playwright 없음", timeout: 90000 }, async () => {
  const types = { html: "text/html", js: "text/javascript", json: "application/json" }, box = { boss: null, friend: [{ id: "stellar", s: "XLM", n: "스텔라루멘" }] }, posts = [];
  let me = "boss", mode = "ok";
  const server = createServer((req, res) => {
    const path = req.url.split("?")[0], js = (j, st = 200) => { res.statusCode = st; res.setHeader("content-type", "application/json; charset=utf-8"); res.end(JSON.stringify(j)); };
    if (path === "/api/me") return js({ id: me, admin: me === "boss" });
    if (path === "/api/coins") {
      if (mode === "old") { res.statusCode = 404; return res.end("not found"); }
      if (req.method === "GET") return js({ fav: box[me], one: null, past: [] });
      let b = ""; req.on("data", (x) => (b += x)); req.on("end", () => { const r = JSON.parse(b); posts.push(r); if (mode === "fail") return js({ error: "지금은 모두 합친 코인이 꽉 찼어요" }, 400); box[me] = r.fav; js({ ok: true, dispatched: true, fav: r.fav, one: null, past: [] }); }); return;
    }
    if (path.startsWith("/api/")) return js({}, 404);
    try { const body = DATA[path] ? JSON.stringify(DATA[path]) : readFileSync(new URL(`../docs${path}`, import.meta.url)); res.setHeader("content-type", `${types[path.split(".").pop()] || "text/plain"}; charset=utf-8`); res.end(body); }
    catch { res.statusCode = 404; res.end(); }
  });
  await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
  const browser = await chromium.launch(), errs = [];
  const open = async (id, viewport = { width: 1600, height: 950 }) => {
    me = id; const p = await browser.newPage({ viewport }); await p.addInitScript(() => localStorage.setItem("abseen", "1")); /* 첫 안내 팝업은 이미 본 것으로 */ p.on("pageerror", (e) => errs.push(e.message)); await p.clock.setFixedTime(new Date(NOW));
    await p.route(/^https?:\/\/(?!127\.0\.0\.1)/, (r) => r.request().url().includes("ids=stellar") ? r.fulfill({ json: [{ id: "stellar", current_price: 0.1154, market_cap: 4e9, market_cap_rank: 21, price_change_percentage_24h_in_currency: 1.5, sparkline_in_7d: { price: [1, 2, 3, 4, 5] } }], headers: { "access-control-allow-origin": "*" } }) : r.abort());
    await p.addInitScript(() => localStorage.setItem("cyview", '"sum"'));
    await p.goto(`http://127.0.0.1:${server.address().port}/index.html`); await p.waitForFunction(() => document.querySelector("#acct")?.textContent.includes("👤") && document.querySelector('#filters [data-c="crypto"]'));
    await p.evaluate(() => document.querySelector('#filters [data-c="crypto"]').click()); await p.waitForSelector("#cry .cyc4");
    p.names = () => p.$$eval("#cry .cyc4 .cyc4h>b", (L) => L.map((x) => x.textContent)); p.has = (t) => p.waitForFunction((t) => document.querySelector("#cry").textContent.includes(t), t, { timeout: 8000 }); return p;
  };
  try {
    const p = await open("boss"); await p.has("내가 관심있는 코인 8종"); await p.has("지금 4/8종"); assert.ok(!(await p.textContent("#cry")).includes("핵심 4코인"));
    assert.deepEqual(await p.names(), ["비트코인", "이더리움", "XRP", "솔라나"]);
    await p.click("#cry .wadd"); await p.fill("#cfq", "도지"); await p.waitForSelector('[data-cfadd="dogecoin"]'); await p.fill("#cfq", "doge");
    assert.deepEqual(await p.$$eval("[data-cfadd]", (L) => L.map((x) => x.dataset.cfadd)), ["dogecoin", "doge-fake"], "기호가 같으면 시가총액 순");
    await p.fill("#cfq", "없는코인"); await p.has("맞는 코인이 없어요"); await p.fill("#cfq", "BTC"); assert.ok(await p.isDisabled('[data-cfadd="bitcoin"]'));
    await p.fill("#cfq", "DOGE"); await p.click('[data-cfadd="dogecoin"]'); await p.has("'도지코인' 넣기를 마쳤어요."); await p.has("지금 5/8종");
    assert.deepEqual(posts.at(-1).fav.at(-1), { id: "dogecoin", s: "DOGE", n: "도지코인" }); await p.has("업비트 유의 종목"); await p.has("새 값을 못 받아");
    // 아직 모으지 않은 코인은 시세만 먼저
    await p.fill("#cfq", "스텔라"); await p.click('[data-cfadd="stellar"]'); await p.has("시세만 먼저 보여 드려요"); await p.has("$0.115");
    for (const i of [0, 1]) { await p.fill("#cfq", "TST" + i); await p.click(`[data-cfadd="test-${i}"]`); await p.has(`지금 ${7 + i}/8종`); }
    assert.ok(await p.isDisabled("#cfq")); await p.has("8종이 모두 찼어요"); await p.has("자료를 모으는 중이에요");
    // 빼기와 되돌리기
    await p.click('.cyc4 [data-cfdel="bitcoin"]'); await p.has("'비트코인' 빼기를 마쳤어요."); assert.ok(!(await p.names()).includes("비트코인"));
    await p.click("[data-cfundo]"); await p.has("되돌렸어요."); assert.equal((await p.names())[0], "비트코인"); assert.equal(box.boss.length, 8);
    // 실패하면 원래 목록으로
    mode = "fail"; await p.click('.cyc4 [data-cfdel="ripple"]'); await p.has("⚠ 지금은 모두 합친 코인이 꽉 찼어요"); assert.ok((await p.names()).includes("XRP")); mode = "ok";
    // 상위 코인 표와 기사 코인 줄도 내 코인을 따라감
    await p.click('#cry [data-cyv="mkt"]'); await p.has("상위 코인 흐름"); assert.deepEqual(await p.$$eval("#cry tr.cyhot td.nm b", (L) => L.slice(0, 5).map((x) => x.textContent)), ["⭐ BTC", "⭐ ETH", "⭐ XRP", "⭐ SOL", "⭐ DOGE"]);
    await p.click('#cry [data-cyv="news"]'); assert.ok((await p.textContent("#cry .cycoin")).includes("도지코인"));
    // 다른 아이디는 자기 것만, 휴대폰에서 가로로 넘치지 않음
    const q = await open("friend", { width: 390, height: 844 }); await q.has("지금 1/8종"); assert.deepEqual(await q.names(), ["스텔라루멘"]);
    await q.evaluate(() => document.querySelector("#cry .wadd").click()); assert.ok(await q.evaluate(() => document.querySelector("#cry").scrollWidth <= document.querySelector("#cry").clientWidth + 1));
    // 워커를 아직 안 바꿨으면 예전 4종을 보이고, 누르면 까닭을 말함
    mode = "old"; const o = await open("boss"); await o.has("지금 4/8종"); await o.click('.cyc4 [data-cfdel="solana"]'); await o.has("중계 서버(워커) 업데이트가 필요해요"); assert.equal((await o.names()).length, 4);
    assert.deepEqual(errs, []);
  } finally { await browser.close(); server.close(); }
});
