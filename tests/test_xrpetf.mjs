// 미국 XRP ETF 표와 성격 설명 회귀 테스트(2026-12-28).   node --test tests/test_xrpetf.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";

let chromium = null;
try { ({ chromium } = createRequire(import.meta.url)("playwright")); } catch { /* 브라우저가 없는 곳에서는 건너뛰어요 */ }
const read = (f) => readFileSync(new URL(`../${f}`, import.meta.url), "utf8");
const G = JSON.parse(read("docs/data/xrp_etf.json")), NOW = "2026-12-28T03:00:00Z", at = "2026-12-28T02:30:00+00:00";

test("성격·수수료 자료", () => {
  assert.equal(new Set(G.items.map((x) => x.t)).size, 7);
  for (const x of G.items) {
    for (const k of ["name", "what", "see", "ex", "since", "source_url", "source_tier", "as_of_timestamp", "max_age_hours"]) assert.ok(x[k], `${x.t} ${k}`);
    assert.ok(G.kinds[x.kind] && x.fee > 0 && x.fee < 3 && x.sources.every((s) => /^https:/.test(s.url)), x.t);
  }
  const tips = read("docs/tips.js"), direct = /사세요|파세요|매수하세요|매도하세요|비중을 (줄|늘)이세요/;
  for (const [k, v] of Object.entries(G.kinds)) assert.ok(tips.includes(`[".xek", /^${k}$/, ${JSON.stringify(v)}]`), `tips.js 와 다름: ${k}`);
  assert.doesNotMatch(JSON.stringify(G), direct);
});

// 거래일 30개. 움직이는 ETF 는 마지막 날에 들어오고, 멈춘 ETF 는 보유량과 금액이 끝까지 같아요
const days = Array.from({ length: 42 }, (_, i) => new Date(Date.parse("2026-12-24T00:00:00Z") - (41 - i) * 864e5)).filter((d) => d.getUTCDay() % 6).map((d) => d.toISOString().slice(0, 10));
const live = (n, flow, who) => days.map((d, i) => [d, i === days.length - 1 ? n + flow : n, i === days.length - 1 ? flow : 0, i === days.length - 1 ? flow : 0, n + i, "computed", who]);
const xrp = { updated: at, news: [], chain: { days: {} }, more: {}, kr_ex: [], at: {}, missing: [], market: days.map((d) => [d, 0.8, 1e6, 0, 0, 1000, 1, 0]),
  etf: { source: "", totals: days.map((d) => [d, 1e9, 8e8, 0, 1e5, 4, "settled"]), funds: { XRP: live(4e8, 5e6, "Bitwise"), XRPZ: live(3e8, -2e6, "Franklin Templeton"), GXRP: days.map((d) => [d, 64836426, null, null, 7e7, "excluded", "Grayscale"]), BITW: days.map((d) => [d, 2e7, 0, 0, 2e7, "computed", "Bitwise"]) } } };

test("XRP ETF 표", { skip: chromium ? false : "playwright 없음", timeout: 60000 }, async () => {
  let guide = true;
  const server = createServer((req, res) => {
    const path = req.url.split("?")[0], js = (o, c = 200) => { res.statusCode = c; res.setHeader("content-type", "application/json; charset=utf-8"); res.end(JSON.stringify(o)); };
    if (path === "/api/me") return js({ id: "tester", admin: false });
    if (path.startsWith("/api/") || (path === "/data/xrp_etf.json" && !guide)) return js({}, 404);
    if (path === "/xrp.json") return js(xrp);
    try { res.setHeader("content-type", `${{ html: "text/html", js: "text/javascript", json: "application/json" }[path.split(".").pop()] || "text/plain"}; charset=utf-8`); res.end(readFileSync(new URL(`../docs${path}`, import.meta.url))); } catch { res.statusCode = 404; res.end(); }
  });
  await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
  const browser = await chromium.launch();
  try {
    for (const [width, ok] of [[1600, true], [390, true], [1200, false]]) {
      guide = ok; const p = await browser.newPage({ viewport: { width, height: 900 } }), errors = [];
      await p.clock.install({ time: new Date(NOW) }); p.on("pageerror", (e) => errors.push(e.message)); await p.route(/^https?:\/\/(?!127\.0\.0\.1)/, (r) => r.abort());
      await p.goto(`http://127.0.0.1:${server.address().port}/index.html`); await p.waitForSelector('#filters [data-c="xrp"]', { state: "attached" });
      const click = (q) => p.evaluate((q) => document.querySelector(q).click(), q), rows = () => p.evaluate(() => [...document.querySelectorAll(".xet tbody tr")].map((r) => [...r.cells].map((c) => c.textContent.trim())));
      await click('#filters [data-c="xrp"]'); await p.waitForSelector(".xet table");
      const all = await p.evaluate(() => document.querySelector("#xrpv").textContent), R = Object.fromEntries((await rows()).map((r) => [r[0].match(/^[A-Z]+(?=[A-Z][a-z])/)[0], r]));
      assert.match(all, /미국 XRP ETF 4개 견주기.*한 줄씩 견준 표예요.*지금 이렇게 읽어요.*판단에 쓰는 법/s);
      assert.match(R.XRP.join("|"), /\+\$500만/); assert.match(R.XRPZ.join("|"), /−\$200만/); assert.match(R.XRP.at(-1), /12\/24.*들어옴/);
      // 멈춘 값은 0 이 아니라 '확인 안 됨'
      for (const t of ["GXRP", "BITW"]) { assert.match(R[t].join("|"), /부터 그대로/); assert.equal(R[t].filter((c) => c === "확인 안 됨").length, 6, t); assert.ok(!R[t].includes("0"), t); }
      if (ok) assert.match(all, /ETF 4개는 어떤 성격인가요.*현물형.*신탁 전환형.*코인 지수형.*비트코인이 75%쯤/s), assert.match(all, /4,430만개로 확인돼/);
      else assert.match(all, /성격 설명을 이번에 못 받았어요/);
      // 1년을 고르면 같은 칸이 두 번 나오지 않아요
      const n = await p.evaluate(() => document.querySelectorAll(".xet th").length); assert.equal(n, 12);
      await p.evaluate(() => [...document.querySelectorAll("#xrpv button")].find((b) => b.textContent.trim() === "1년").click()); await p.waitForFunction(() => document.querySelectorAll(".xet th").length === 11);
      assert.ok((await rows()).every((r) => r.length === 11));
      await p.waitForFunction(() => document.documentElement.scrollWidth <= innerWidth + 1, null, { timeout: 5000 }); // 표를 카드로 푸는 일은 그린 뒤 잠깐 있다가 해요
      assert.deepEqual(errors, []); await p.close();
    }
  } finally { await browser.close(); server.close(); }
});
