// 🧭 전체 흐름·테마 형성 화면 회귀 테스트(2026-12-28 사용자 요청)
//   node --test tests/test_themeflow.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";

let chromium = null;
try { ({ chromium } = createRequire(import.meta.url)("playwright")); } catch { /* 브라우저가 없는 곳에서는 건너뛰어요 */ }
const read = (f) => JSON.parse(readFileSync(new URL(`../docs/${f}`, import.meta.url)));
const cat = read("industry_ai.json").catalog, ai = read("flow_ai.json"), mine = ai.themes[0], NOW = "2026-12-28T03:00:00Z";
const T = (name, group, st, w, m) => ({ name, group, n: 9, w, m, q: 1, gap: 0, st, since: "2026-12-24" });
const FLOW = { updated: NOW, asof: "2026-12-24", started: "2026-12-24", base: [0, 0, 0], cut: { w: 3, m: 7, q: 10, gap: 8 },
  industries: Object.fromEntries(cat.map((c, i) => [c.id, { n: 9, w: i, m: -i, q: 0, gap: 0, st: "잠잠", since: "2026-12-24", themes: [] }])),
  themes: { 14: T("시험 새 테마", "반도체", "새로 움직임", 5, 1), [mine.no]: T(mine.name, mine.group, "퍼지는 중", 1, 9) }, log: [] };
const stocks = Object.fromEntries(mine.codes.map((c) => [c, ["회사" + c, 100, 1, 1, 100, "코스닥"]]));
const DATA = { "/theme_flow.json": FLOW, "/news.json": { updated: NOW, sources: [], items: [] },
  "/themes.json": { updated: NOW, open: false, price_basis: "regular_close", stocks, groups: [{ name: mine.group, desc: "시험", n: 6, avg: 1, up: 6, down: 0,
    themes: [{ no: mine.no, name: mine.name, chg: 1, rise: 6, fall: 0, flat: 0, codes: mine.codes, by: "board", why: mine.why, out: mine.out, notes: mine.notes }] }] } };

test("전체 흐름·테마 형성", { skip: chromium ? false : "playwright 없음", timeout: 60000 }, async () => {
  const types = { html: "text/html", js: "text/javascript", json: "application/json" };
  const server = createServer((req, res) => {
    const path = req.url.split("?")[0];
    try {
      const body = path === "/api/me" ? '{"id":"tester","admin":false}' : path === "/api/watch" ? '{"list":["coin:KRW-BTC"]}' : DATA[path] ? JSON.stringify(DATA[path]) : readFileSync(new URL(`../docs${path}`, import.meta.url));
      res.setHeader("content-type", `${path.startsWith("/api") ? "application/json" : types[path.split(".").pop()] || "text/plain"}; charset=utf-8`); res.end(body);
    } catch { res.statusCode = 404; res.end(); }
  });
  await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
  const browser = await chromium.launch(), url = `http://127.0.0.1:${server.address().port}/index.html`;
  try {
    await Promise.all([{ width: 1600, height: 900 }, { width: 390, height: 844 }].map(async (viewport) => {
      const p = await browser.newPage({ viewport }), errors = [];
      p.on("pageerror", (e) => errors.push(e.message));
      await p.route(/^https?:\/\/(?!127\.0\.0\.1)/, (r) => r.abort());
      await p.goto(url);
      const click = (q) => p.evaluate((q) => document.querySelector(q).click(), q), text = (q) => p.textContent(q), wait = (ms = 500) => p.waitForTimeout(ms);
      await p.waitForSelector('#filters [data-c="industry"]', { state: "attached" }); await click('#filters [data-c="industry"]');
      await p.waitForSelector('[data-indv="flow"]'); assert.equal(await p.getAttribute('[data-indv="diag"]', "aria-pressed"), "true", "처음 화면은 산업 진단");
      await click('[data-indv="flow"]'); await p.waitForSelector("#tfd");
      // 산업군마다 소식 카드, 고른 소식은 아래에 파급력·투자 관점·연관 회사·전망까지
      assert.equal((await p.$$("[data-tfk]")).length, ai.issues.length);
      const body = await text("#idpane");
      for (const w of ["얼마나 파급력이 있나요?", "앞으로 투자를 생각해도 괜찮을까요?", "무슨 뜻", "이렇게 읽어요", "이렇게 되면 이렇게 돼요", "판단에 쓰는 법", "연관 회사", "앞으로 어떻게 될까요?", "다음에 확인할 날", "아직 확인하지 못한 것"]) assert.ok(body.includes(w), w);
      const other = ai.issues.at(-1); await click(`[data-tfk="${other.id}"]`); await wait(); assert.ok((await text("#tfd")).includes(other.title));
      const y = () => p.evaluate(() => document.querySelector('[data-tfs="퍼지는 중"]').getBoundingClientRect().top);
      // 산업 30개 표와 단계 고르기: 누른 단추는 제자리
      assert.equal((await p.$$(".tft tbody tr")).length, cat.length); assert.ok((await text(".tfv .hot")).includes("시험 새 테마"));
      await p.evaluate(() => document.querySelector('[data-tfs="퍼지는 중"]').scrollIntoView({ block: "center" })); await wait(200);
      const y0 = await y(); await click('[data-tfs="퍼지는 중"]'); await wait(700); assert.ok(Math.abs(await y() - y0) <= 3, "단추가 움직였어요");
      assert.ok(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
      // 테마를 누르면 국내 테마에서 보이토스 분류와 종목마다 넣은 까닭
      await click(`[data-tft="${mine.no}"]`); await p.waitForSelector(".tfmy"); assert.ok((await text(".tfmy")).includes(Object.values(mine.notes)[0]));
      await wait(1200); assert.ok(await p.evaluate(() => { const t = document.querySelector("#tst").getBoundingClientRect().top; return t >= 0 && t < innerHeight * 0.6; }), "고른 테마가 화면 안에 보여야 해요");
      // 산업 이름을 누르면 그 산업의 진단, 거기서 관련 소식으로 돌아와요
      await click('#filters [data-c="industry"]'); await p.waitForSelector(".tfi"); await click('.tfi[data-indk="로봇"]'); await p.waitForSelector(".evchips [data-tfk]");
      assert.match(await text("#idpane .idans"), /로봇/); await click('.evchips [data-tfk]'); await p.waitForSelector("#tfd"); const bodyOf = await text("#tfd"); assert.ok(ai.issues.some((x) => x.industries.includes("로봇") && bodyOf.includes(x.title)));
      assert.deepEqual(errors, []); await p.close();
    }));
  } finally { await browser.close(); server.close(); }
});
