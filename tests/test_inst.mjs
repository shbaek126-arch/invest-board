// 세계 기관 보유종목 화면: 종합 인사이트 셈법, 기관 칸 크기, 자산 순위.   node --test tests/test_inst.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";

let chromium = null;
try { ({ chromium } = createRequire(import.meta.url)("playwright")); } catch { /* 브라우저가 없는 곳에서는 건너뛰어요 */ }
const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");
const html = read("../docs/index.html"), INST = JSON.parse(read("../docs/data/inst_profile.json"));
const { ihCalc, ihLines } = new Function(`const jo=(w,a)=>w+a;${html.slice(html.indexOf("const IH_MOVE="), html.indexOf("function ihView("))};return{ihCalc,ihLines}`)();
const h = (ticker, weight, chg, chg_pct, o = {}) => ({ cusip: ticker, ticker, issuer: ticker, kr: "", cls: "COM", value: weight * 1e9, shares: 1000, weight, streak: 3, since: "2026-03-31", capped: false, sector: "반도체", chg, chg_pct, ...o });
const f = (name, holds, o = {}) => ({ name, desc: "", cik: 1, period: "2026-09-30", filed: "2026-11-13", total: 1e11, n: holds.length, quarters: 9, holds, sold: [], sectors: [["반도체", 30], ["은행", 10]], ...o });
const FS = [
  f("블랙록", [h("NVDA", 6, "늘림", 20), h("SPLT", 1, "늘림", 100), h("XOM", 1, "신규", null)], { sold: [{ ticker: "EXMOC", issuer: "EXXON", kr: "", sector: "석유" }] }),
  f("JP모건", [h("NVDA", 6, "늘림", 20), h("SPLT", 1, "늘림", 100), h("AAPL", 3, "줄임", -2)]),
  f("시타델", [h("NVDA", 6, "신규", null), h("SPLT", 1, "늘림", 100), h("GOOGL", 2, "줄임", -50), h("GOOG", 2, "늘림", 50)], { sectors: [["은행", 20]] }),
  f("코튜", [h("NVDA", 6, "늘림", 3)], { sold: [{ ticker: "TSLA", issuer: "TESLA", kr: "", sector: "자동차" }] }),
  f("테마섹", [h("NVDA", 6, "유지", 0)], { sold: [{ ticker: "TSLA", issuer: "TESLA", kr: "", sector: "자동차" }] }),
  f("소로스 펀드", [h("NVDA", 6, "유지", 0), h("XOM", 1, "신규", null)], { sold: [{ ticker: "EA", issuer: "EA", kr: "", sector: "기타", gone: true }, { ticker: "EXMOC", issuer: "EXXON", kr: "", sector: "석유" }] }),
  f("르네상스", [h("NVDA", 6, "유지", 0), h("XOM", 1, "신규", null)]),
  f("사이언", [h("NVDA", 50, "신규", null)], { period: "2025-09-30" }),
];

test("최근 분기를 낸 기관만, 같은 무게로, 5% 넘는 변화만 세요", () => {
  const I = ihCalc(FS, INST.filers);
  assert.equal(I.n, 7); assert.deepEqual(I.old.map((x) => x.name), ["사이언"]);
  assert.deepEqual(I.sec.map((x) => [x[0], Math.round(x[1])]), [["반도체", 64], ["은행", 36]]);
  assert.deepEqual(I.up.map((x) => [x.name, x.up, x.down.length]), [["NVDA", ["JP모건", "시타델"], 0]], "지수 운용사·5% 안쪽·주식 나누기는 빼요");
  assert.deepEqual(I.split.sort(), ["SPLT", "엑슨모빌"]);
  assert.deepEqual(I.down.map((x) => [x.k, x.down]), [["TSLA", ["코튜", "테마섹"]]]);
  const g = I.common.concat(ihCalc([FS[2], { ...FS[2], name: "아크인베스트" }], {}).common).find((x) => x.k === "GOOGL");
  assert.equal(g.name, "알파벳(구글)");
  assert.match(ihLines(I).join(" "), /반도체 64%/);
});

test("화면: 칸 크기가 같고, 순위를 바꿔 볼 수 있고, 긴 설명은 맨 아래", { skip: chromium ? false : "playwright 없음", timeout: 90000 }, async () => {
  let ok = true;
  const all = INST.filers, DATA = { "/holdings.json": { updated: "2026-12-27T00:00:00Z", filers: Object.keys(all).map((n) => ({ ...FS[1], name: n })), common: [] } };
  const types = { html: "text/html", js: "text/javascript", json: "application/json" };
  const server = createServer((req, res) => {
    const path = req.url.split("?")[0];
    try {
      if (!ok && path === "/data/inst_profile.json") throw 0;
      const body = DATA[path] ? JSON.stringify(DATA[path]) : readFileSync(new URL(`../docs${path}`, import.meta.url));
      res.setHeader("content-type", `${types[path.split(".").pop()] || "text/plain"}; charset=utf-8`); res.end(body);
    } catch { res.statusCode = 404; res.end(); }
  });
  await new Promise((r) => server.listen(0, "127.0.0.1", r));
  const browser = await chromium.launch(), url = `http://127.0.0.1:${server.address().port}/index.html`;
  try {
    for (const viewport of [{ width: 1480, height: 900 }, { width: 390, height: 844 }]) {
      ok = true;
      const p = await browser.newPage({ viewport }), errors = []; p.on("pageerror", (e) => errors.push(e.message));
      await p.route(/githubusercontent/, (r) => r.abort());
      await p.addInitScript(() => { localStorage.setItem("cat", '"money"'); localStorage.setItem("msub", '"hold"'); });
      await p.goto(url);
      await p.waitForSelector(".chipsel button"); await p.waitForSelector(".irseg");
      const w = await p.$$eval(".chipsel button", (B) => B.map((b) => [Math.round(b.offsetWidth), b.offsetHeight, b.querySelector("small").scrollWidth > b.querySelector("small").clientWidth + 1]));
      assert.equal(w.length, 20); assert.equal(new Set(w.map((x) => x[1])).size, 1, "높이가 같아야 해요");
      assert.ok(Math.max(...w.map((x) => x[0])) - Math.min(...w.map((x) => x[0])) <= 1, "폭이 같아야 해요"); assert.ok(!w.some((x) => x[2]), "설명이 잘리지 않아야 해요");
      assert.doesNotMatch(await p.textContent(".chipsel"), /버핏|Portfolio/);
      const last = await p.textContent(".innote"); assert.match(last, /Vanguard Portfolio Management/); assert.match(last, /그레그 에이블/);
      const rows = () => p.$$eval(".irseg + table tbody tr", (R) => R.map((r) => r.innerText));
      assert.match((await rows())[0], /블랙록/); assert.equal((await rows()).length, 20);
      await p.click('[data-irk="bank"]'); assert.match((await rows())[0], /중국공상은행/);
      await p.click('[data-irk="here"]'); const here = await rows(); assert.equal(here.length, 20); assert.match(here[19], /미확인/);
      assert.ok(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), "가로로 넘치지 않아야 해요");
      ok = false; await p.reload();
      await p.waitForFunction(() => /순위 자료를 못 받았어요/.test(document.querySelector("#mny").textContent));
      assert.equal(await p.locator(".chipsel button").count(), 20);
      assert.deepEqual(errors, []); await p.close();
    }
  } finally { await browser.close(); server.close(); }
});
