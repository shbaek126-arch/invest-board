// 네이버 증권 링크는 PC 화면으로(2026-12-29 사용자 요청).   node --test tests/test_naverpc.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";

const html = readFileSync(new URL("../docs/index.html", import.meta.url), "utf8");
const src = html.slice(html.indexOf("const NV="), html.indexOf("const linkLabel="));
const { nvPc, link } = new Function(src + ";return {nvPc,link}")();
const M = "https://m.stock.naver.com/", P = "https://stock.naver.com/";

test("휴대폰 주소를 PC 에 있는 자리로 바꿔요", () => {
  for (const [a, b] of [
    ["domestic/stock/196170/total", "domestic/stock/196170/price"], ["domestic/stock/0009K0/price", "domestic/stock/0009K0/price"],
    ["domestic/stock/196170/finance/quarter", "domestic/stock/196170/investmentinfo"], ["domestic/stock/196170/investor", "domestic/stock/196170/tradingTrend"],
    ["domestic/stock/196170/trend", "domestic/stock/196170/tradingTrend"], ["domestic/stock/196170/news", "domestic/stock/196170/news"],
    ["domestic/stock/196170/discussion", "domestic/stock/196170/discussion"], ["domestic/stock/196170/research", "domestic/stock/196170/research"],
    ["worldstock/stock/PLUG.O/total", "worldstock/stock/PLUG.O/price"], ["worldstock/stock/CASY.O/finance/quarter", "worldstock/stock/CASY.O/finance/overview"],
    ["worldstock/etf/CORN/total", "worldstock/etf/CORN.K/price"], ["worldstock/etf/SLV/total", "worldstock/etf/SLV/price"],
    ["domestic/theme", "market/stock/kr/theme"], ["worldstock/home/USA/marketValue/NASDAQ", "market/stock/usa"],
    ["marketindex/domesticInterest/KFIA103009", "marketindex/domesticInterest/KFIA103009"], ["api/index/KOSPI/basic", "domestic/index/KOSPI/price"], ["", ""],
  ]) assert.equal(nvPc(M + a), P + b, a);
  for (const u of ["https://n.news.naver.com/article/1", "https://dart.fss.or.kr/x", P + "domestic/stock/196170/price", "#a", null]) assert.equal(nvPc(u), u);
});

test("시세 칸의 네이버 링크", () => {
  assert.equal(link({ t: "kr", id: "196170" }), P + "domestic/stock/196170/price");
  assert.equal(link({ t: "us", id: "PLUG.O" }), P + "worldstock/stock/PLUG.O/price");
  assert.equal(link({ t: "idx", url: M + "api/index/KOSPI/basic" }), P + "domestic/index/KOSPI/price");
  assert.equal(link({ t: "idx", url: "https://api.stock.naver.com/index/.VIX/basic" }), P + "worldstock/index/.VIX/price");
  assert.equal(link({ t: "idx", url: "https://api.stock.naver.com/marketindex/exchange/FX_USDKRW" }), P + "marketindex/exchange/FX_USDKRW");
});

test("화면 코드에 휴대폰 링크를 직접 적지 않아요", () => assert.doesNotMatch(html, /href="https:\/\/m\.stock\.naver\.com/));

let chromium = null;
try { ({ chromium } = createRequire(import.meta.url)("playwright")); } catch { /* 브라우저가 없는 곳에서는 건너뛰어요 */ }
test("자료 파일의 휴대폰 주소도 화면에서는 PC 주소예요", { skip: chromium ? false : "playwright 없음", timeout: 60000 }, async () => {
  const types = { html: "text/html", js: "text/javascript", json: "application/json" };
  const server = createServer((req, res) => {
    const path = req.url.split("?")[0];
    try { const b = readFileSync(new URL(`../docs${path}`, import.meta.url)); res.setHeader("content-type", `${types[path.split(".").pop()] || "text/plain"}; charset=utf-8`); res.end(b); } catch { res.statusCode = 404; res.end(); }
  });
  await new Promise((ok) => server.listen(0, "localhost", ok));
  const browser = await chromium.launch();
  try {
    const p = await browser.newPage(); await p.route(/^https?:\/\/(?!localhost)/, (r) => r.abort());
    await p.goto(`http://localhost:${server.address().port}/index.html`); await p.waitForSelector("#filters [data-c]", { state: "attached" });
    await p.evaluate((u) => { const d = document.createElement("div"); d.innerHTML = `<a id="nvt" href="${u}">차트</a>`; document.body.append(d); }, M + "domestic/stock/196170/total");
    await p.waitForSelector("#nvt[data-to]", { state: "attached" });
    assert.equal(await p.getAttribute("#nvt", "href"), P + "domestic/stock/196170/price"); assert.equal(await p.getAttribute("#nvt", "data-to"), "네이버");
  } finally { await browser.close(); server.close(); }
});
