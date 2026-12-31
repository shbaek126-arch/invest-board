// 종목별 매수·매도 추세 (2026-12-31 사용자 요청): 숫자·추세 이름·그래프·날마다 숫자.   node --test tests/test_invtrend.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";

let chromium = null;
try { ({ chromium } = createRequire(import.meta.url)("playwright")); } catch { /* 브라우저가 없는 곳에서는 건너뛰어요 */ }

const day = (i) => new Date(Date.UTC(2026, 0, 5) + i * 864e5).toISOString().slice(0, 10);
// 260일: 앞 200일은 개인 추정. 외국인은 줄곧 사고, 기관은 마지막 5일만 돌아서고, 개인은 나머지
const row = (i) => { const f = 10, o = i >= 255 ? 8 : -6, i1 = i < 200 ? -(f + o) : -(f + o) + 1; return { f, o, i: i1, est: i < 200 }; };
const file = (n) => JSON.stringify({ c: "111111", n, rows: Array.from({ length: 260 }, (_, i) => { const r = row(i); return [day(i).replace(/-/g, ""), r.f, r.o, r.i, 12, 1000 + i, ...(r.est ? [1] : [])]; }) });
const stock = (c, n) => ({ c, n, mk: "P", cap: 1000, sec: "반도체", ind: "반도체", f: [1, 1, 1, 1, 1, 1], o: [1, 1, 1, 1, 1, 1], i: [1, 1, 1, 1, 1, 1], st: [1, 1, 1], fr: [1, 1, 1, 1], px: 1, ch20: 1, d: "20260921", days: 260, spark: [] });

test("종목별 매수·매도 추세", { skip: chromium ? false : "playwright 없음", timeout: 90000 }, async () => {
  const flows = Array.from({ length: 260 }, (_, i) => { const r = row(i); return [day(i), r.f, r.o, r.i, 12, ...(r.est ? [1] : [])]; });
  const DATA = {
    "/flows.json": JSON.stringify({ investors: { KOSPI: Array.from({ length: 30 }, (_, i) => [day(230 + i).replace(/-/g, ""), 1, 1, 1, 1]), KOSDAQ: [] }, detail_names: [], deposit: [] }),
    "/whobuys.json": JSON.stringify({ periods: [1, 5, 20, 60, 120, 250], asof: "20260921", stocks: [stock("111111", "가나전자"), stock("222222", "다라화학"), stock("333333", "못받음")], sectors: [], nps: {} }),
    "/inv/111111.json": file("가나전자"), "/inv/222222.json": file("다라화학"),
    "/watch.json": JSON.stringify({ updated: "2026-09-21T09:00:00Z", start: "2026-01-01", failed: [], items: [{ id: "444444", type: "kr", name: "내종목", last: 1259, date: day(259), chart: flows.map((r, i) => [r[0], 1000 + i, 10]), flows, trend: {}, news: [], disc: [], signals: [], moves: [], chg: {}, links: [] }, { id: "555555", type: "kr", name: "남의종목", flows, chart: [], trend: {}, news: [], disc: [], signals: [], moves: [], chg: {}, links: [] }] }),
  };
  const types = { html: "text/html", js: "text/javascript", json: "application/json" };
  const server = createServer((req, res) => {
    const path = req.url.split("?")[0], js = (j) => { res.setHeader("content-type", "application/json; charset=utf-8"); res.end(JSON.stringify(j)); };
    if (path === "/api/me") return js({ id: "tester", admin: false });
    if (path === "/api/track") return js({ start: "2026-01-01", current: [{ id: "444444", type: "kr", name: "내종목" }], past: [] });
    if (path === "/api/watch") return js({ list: [] });
    try { if (path === "/inv/333333.json") throw 0; const b = DATA[path] || readFileSync(new URL(`../docs${path}`, import.meta.url)); res.setHeader("content-type", `${types[path.split(".").pop()] || "text/plain"}; charset=utf-8`); res.end(b); } catch { res.statusCode = 404; res.end(); }
  });
  await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
  const browser = await chromium.launch();
  try {
    for (const viewport of [{ width: 1600, height: 950 }, { width: 390, height: 844 }]) {
      const p = await browser.newPage({ viewport }), errors = []; p.setDefaultTimeout(8000); p.on("pageerror", (e) => errors.push(e.message));
      await p.addInitScript(() => localStorage.setItem("abseen", "1")); await p.route(/^https?:\/\/(?!127\.0\.0\.1)/, (r) => r.abort());
      await p.goto(`http://127.0.0.1:${server.address().port}/index.html`);
      await p.waitForFunction(() => document.querySelector('#filters [data-c="money"]') && typeof trkList === "function" && !trkList().loading && (trkList().current || []).length === 1);
      const click = (q) => p.evaluate((q) => document.querySelector(q).click(), q), txt = (q) => p.textContent(q);
      const cells = (q) => p.evaluate((q) => [...document.querySelectorAll(q)].map((r) => [...r.cells].map((c) => c.textContent.trim())), q);
      await p.waitForTimeout(400); await click('#filters [data-c="money"]'); await p.waitForFunction(() => /내종목/.test(document.querySelector("#ivp h3")?.textContent) && document.querySelector("#ivp .ivch"));
      // 처음에는 내 종목, 남의 종목은 고르는 칸에 없어요
      assert.match(await txt("#ivp h3"), /종목별 매수·매도 추세 · 내종목/);
      const opts = await txt("#ivp select"); assert.match(opts, /내종목.*가나전자.*다라화학/s); assert.doesNotMatch(opts, /남의종목/);
      // 표에서 줄을 누르면 그 종목으로
      await click('tr[data-ivs="111111"] td:first-child'); await p.waitForFunction(() => /가나전자/.test(document.querySelector("#ivp h3").textContent) && document.querySelector("#ivp .ivch"));
      const T = await cells("#ivp .wflt tbody tr");
      assert.deepEqual(T.map((r) => r[0]), ["외국인", "기관", "개인", "그 밖"]);
      assert.deepEqual(T[0].slice(1, 8), ["+10억", "+50억", "+200억", "+600억", "+1,200억", "+2,500억", "계속 사는 중"]);
      assert.deepEqual([T[1][2], T[1][3], T[1][7]], ["+40억", "-50억", "팔다가 사는 쪽으로"]);
      // 그 밖 = 0 − 셋의 합. 개인이 추정인 기간은 지어내지 않고 비워요
      assert.deepEqual(T[3].slice(1, 7), ["-1.0억", "-5.0억", "-20억", "-60억", "-", "-"]);
      assert.match(await txt("#ivp .ivx"), /무슨 뜻.*이렇게 읽어요.*1개월 동안 가장 많이 산 쪽은 외국인.*최근 1주에는 기관\(팔다가 사는 쪽으로\)의 움직임이 달라졌어요.*이렇게 되면.*판단에 쓰는 법/s);
      assert.match(await txt("#ivp .lleg"), /외국인 \+200억.*기관 -50억.*그 밖 -20억/s);
      assert.equal((await cells("#ivp .ivdt tbody tr")).length, 60);
      // 기간을 바꾸면 그래프가 바뀌고, 못 셈한 선은 까닭을 적어요
      await click('[data-per="iv:1년"]'); await p.waitForFunction(() => /1년/.test(document.querySelector("#ivp .ivch h4").textContent));
      assert.doesNotMatch(await txt("#ivp .lleg"), /그 밖/); assert.match(await txt("#ivp .ivch"), /이 기간에는 선을 그리지 않았어요/); await click('[data-per="iv:1개월"]');
      // 못 받은 종목은 0 이 아니라 못 받았다고
      await p.selectOption("#ivp select", "333333"); await p.waitForFunction(() => /못 받았어요/.test(document.querySelector("#ivp").textContent));
      await p.selectOption("#ivp select", "222222"); await p.waitForFunction(() => /다라화학/.test(document.querySelector("#ivp h3").textContent));
      const fit = (q) => p.evaluate((q) => { const e = document.querySelector(q); return e.scrollWidth <= e.clientWidth + 1; }, q);
      await p.waitForTimeout(250); assert.ok(await fit("#ivp"), `${viewport.width}px 넘침`);
      // 종목 감시의 수급 칸도 같은 표와 그래프
      await click('#filters [data-c="track"]'); await p.waitForSelector('[data-wt="444444"]'); await click('[data-wt="444444"]'); await p.waitForSelector('[data-wttab="fl"]'); await click('[data-wttab="fl"]');
      await p.waitForSelector("#trk .ivch"); assert.deepEqual((await cells("#trk .wflt tbody tr")).map((r) => r[7]), T.map((r) => r[7]));
      assert.deepEqual(errors, []); await p.close();
    }
  } finally { await browser.close(); server.close(); }
});
