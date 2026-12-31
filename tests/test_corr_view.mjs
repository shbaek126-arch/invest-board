// 정정 이력 상자: 코인 항목에는 주식 목록이 없고, 다른 항목에서는 따로 접힌 칸인지(2026-12-31 사용자 요청).   node --test tests/test_corr_view.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";

let chromium = null;
try { ({ chromium } = createRequire(import.meta.url)("playwright")); } catch { /* 브라우저가 없는 곳에서는 건너뛰어요 */ }

const at = new Date().toISOString();
const cat = { n: 0, last: [], holds: [{ status: "미확인", field: "보이토스 정리", reason: "갱신 시각 모름", source_url: "https://example.com" }] };
const stock = (name, mk, more) => ({ name, mk, status: "확인", alerts: [], ...more });
const DATA = {
  "/news.json": { updated: at, sources: [], items: [] }, "/topic_news.json": { items: [] }, "/config.json": { relay: "" },
  "/corrections.json": { updated: at, since: at, max_age_hours: 3, cats: { crypto: cat, xrp: cat, trade: cat, own: cat } },
  "/amend.json": { updated: at, near: 90, days: 400, summary: { all: 3, kr: 1, us: 1, coin: 1, ok: 2, hold: 0, unknown: 0, na: 1, high: 1, high_docs: 1, caution: 0, unparsed: 0, unread: 0, us_unread: 1, deals: 0, deals_changed: 0, deals_unread: 0, out: 0, crypto_obs: 24 },
    crypto: { collector: "연결됨", note: "코인 설명이에요.", pipeline: [{ name: "XRP", n: 8 }] },
    items: { "000001": stock("가나주식", "kr", { grade: "high" }), AAA: stock("에이주식", "us", { n_amend: 2 }), XRP: { name: "XRP", mk: "coin", status: "대상 아님", alerts: [] } } },
};

test("정정 이력 상자", { skip: chromium ? false : "playwright 없음", timeout: 60000 }, async () => {
  const types = { html: "text/html", js: "text/javascript", json: "application/json" };
  const server = createServer((req, res) => {
    const path = decodeURIComponent(req.url.split("?")[0]);
    try { const body = DATA[path] ? JSON.stringify(DATA[path]) : readFileSync(new URL(`../docs${path}`, import.meta.url)); res.setHeader("content-type", `${types[path.split(".").pop()] || "text/plain"}; charset=utf-8`); res.end(body); }
    catch { res.statusCode = 404; res.end(); }
  });
  await new Promise((ok) => server.listen(0, "localhost", ok));
  const browser = await chromium.launch(), errors = [];
  try {
    const p = await browser.newPage({ viewport: { width: 1700, height: 950 } }); p.setDefaultTimeout(8000); p.on("pageerror", (e) => errors.push(e.message));
    await p.route(/^https?:\/\/(?!localhost)/, (r) => r.abort());
    await p.goto(`http://localhost:${server.address().port}/index.html`); await p.waitForSelector("#filters [data-c]", { state: "attached" });
    const go = async (c) => { await p.evaluate((c) => document.querySelector(`#filters [data-c="${c}"]`).click(), c); await p.waitForFunction((c) => { const e = document.getElementById("corr"); return e && e.dataset.cat === c && /정정 이력 0건/.test(e.textContent); }, c); };
    const text = () => p.locator("#corr").evaluate((e) => e.textContent);
    for (const c of ["crypto", "xrp"]) {
      await go(c); await p.waitForFunction(() => /가상자산 가드레일/.test(document.getElementById("corr").textContent));
      const t = await text(); assert.match(t, /보이토스 정리/); assert.doesNotMatch(t, /전체 종목 정정 현황|종목 보기|가나주식|에이주식/, c);
    }
    for (const c of ["trade", "own"]) {
      await go(c); const all = p.locator("#corr .amall"); assert.equal(await all.count(), 1, c);
      assert.equal(await all.evaluate((d) => d.open), false, "처음에는 접혀 있어요");
      assert.equal(await all.evaluate((d) => d === d.parentElement.lastElementChild), true, "이 항목의 이력 아래에 있어요");
      assert.match(await text(), /가나주식/); assert.doesNotMatch(await text(), /가드레일/);
    }
    await p.click("#corr>summary"); await p.click("#corr .amall>summary"); await p.click('#corr [data-ck="high"]>summary');
    DATA["/amend.json"].summary.high_docs = 7;   // 11분 뒤 새 자료가 온 것처럼
    await p.evaluate(() => { const n = Date.now; Date.now = () => n() + 66e4; document.querySelector('#filters [data-c="own"]').click(); });
    await p.waitForFunction(() => /서류 7건/.test(document.getElementById("corr").textContent));
    assert.deepEqual(await p.$$eval("#corr details[open]", (L) => L.map((d) => d.dataset.ck)), ["all", "high"], "자료가 새로 와도 펼친 칸은 그대로예요");
    await go("trade"); assert.equal(await p.locator("#corr details[open]").count(), 0, "다른 항목으로 옮기면 접힌 채예요");
    assert.deepEqual(errors, []);
  } finally { await browser.close(); server.close(); }
});
