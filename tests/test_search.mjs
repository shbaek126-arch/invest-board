// 보드의 모든 검색창 회귀 테스트(2026-12-23 사용자 신고: 검색해도 변화가 없음).   node --test tests/test_search.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";

let chromium = null;
try { ({ chromium } = createRequire(import.meta.url)("playwright")); } catch { /* 브라우저가 없는 곳에서는 건너뛰어요 */ }
const html = readFileSync(new URL("../docs/index.html", import.meta.url), "utf8");

test("새 검색창은 이 시험에도 넣어요", () => {
  const ids = [...html.matchAll(/<input[^>]*\bid="(\w+)"[^>]*placeholder=/g)].map((m) => m[1]).sort();
  assert.deepEqual(ids, ["c1cq", "c1q", "cfq", "cyq", "fq", "oq", "pq", "q", "rvq", "tqi", "wtq"]);
});

const art = (n, title, market = "경제") => ({ id: "rss:" + n, time: "2026-12-23T11:00:00Z", title, summary: "", source: "시험신문", url: "https://a.example/" + n, market });
// 짧은 코드(F)는 이름에 f 가 든 종목이 200개 넘게 앞에 있어도 찾아야 해요
const KR = [["000660", "SK하이닉스", "P", 100, 1, 5], ["005930", "삼성전자", "P", 100, 1, 9], ["910001", "시험 수소", "P", 100, 1, 9], ["910002", "시험필수소비재", "P", 100, 1, 9], ["910003", "시험금리플러스", "P", 100, 1, 9], ...Array.from({ length: 260 }, (_, i) => [String(900000 + i), "FT시험" + i, "P", 100, 0, 1])];
const org = (code, name) => ({ mk: "us", code, name, tags: ["감시"], notes: [] });
const OWN = { updated: "2026-12-23T10:00:00+09:00", items: [org("AAA", "가나전자"), org("BBB", "가나화학"), org("CCC", "다라바이오")] };
const DATA = {
  "/news.json": { updated: "2026-12-23T12:30:00Z", sources: [], items: [art(1, "수소 트램 사업 확정"), art(2, "수소차 판매 늘어"), art(3, "한은, 기준금리 동결")] },
  "/topic_news.json": { items: [] }, "/config.json": { relay: "" },
  "/market/kr.json": { updated: "2026-12-23T12:30:00Z", rows: KR },
  "/market/us.json": { updated: "2026-12-23T12:30:00Z", rows: [["F.N", "F", "포드 모터", "Ford Motor", "NYSE", 10, 1, "1억원"]] },
  "/ownership.json": OWN, "/profile.json": OWN, "/profile_ai.json": { items: {} },
  "/themes.json": { updated: "2026-12-23T12:30:00Z", groups: [{ name: "반도체", themes: [{ no: 1, name: "고대역폭 메모리", chg: 1, codes: ["000660"] }, { no: 2, name: "수소에너지", chg: 1, codes: ["910001"] }] }], stocks: { "000660": ["SK하이닉스", 100, 1, 5, 9], "910001": ["시험수소", 100, 1, 5, 9] } },
};

test("검색창마다 결과나 까닭이 보여요", { skip: chromium ? false : "playwright 없음", timeout: 90000 }, async () => {
  const types = { html: "text/html", js: "text/javascript", json: "application/json" };
  const server = createServer((req, res) => {
    const path = req.url.split("?")[0];
    try {
      const body = DATA[path] ? JSON.stringify(DATA[path]) : readFileSync(new URL(`../docs${path}`, import.meta.url));
      res.setHeader("content-type", `${types[path.split(".").pop()] || "text/plain"}; charset=utf-8`); res.end(body);
    } catch { res.statusCode = 404; res.end(); }
  });
  await new Promise((ok) => server.listen(0, "localhost", ok));
  const browser = await chromium.launch(), base = `http://localhost:${server.address().port}`;
  try {
    const p = await browser.newPage({ viewport: { width: 1920, height: 950 } }), errors = [];
    p.on("pageerror", (e) => errors.push(e.message));
    await p.route(/^https?:\/\/(?!localhost)/, (r) => r.abort());
    await p.goto(base + "/index.html");
    const click = (q) => p.evaluate((q) => document.querySelector(q).click(), q), text = (q) => p.evaluate((q) => document.querySelector(q)?.textContent || "", q);
    const type = async (q, v) => { await p.waitForSelector(q, { state: "attached" }); await p.fill(q, v); };
    const has = (q, rx) => p.waitForFunction(([q, s]) => new RegExp(s, "s").test(document.querySelector(q)?.textContent || ""), [q, rx.source], { timeout: 5000 }).catch(async () => assert.fail(`${q}: ${rx} 없음 · ${(await text(q)).slice(0, 200)}`));
    const go = (c) => click(`#filters [data-c="${c}"]`);
    // 뉴스: 낱말을 띄어 써도 찾고, 모두 들어간 기사만
    await p.waitForSelector("#filters [data-c]", { state: "attached" }); await go("every"); await has("#news", /기준금리/); await type("#q", "트램 수소"); await has("#news", /수소 트램 사업/); assert.doesNotMatch(await text("#news"), /수소차/);
    assert.deepEqual(await p.$$eval("#news mark", (L) => L.map((x) => x.textContent)), ["수소", "트램"]);
    // 검색어와 이어지는 항목: 이름·분야가 맞는 것만, 보던 화면 이름은 넣지 않아요
    await go("policy"); await p.fill("#q", "수소"); await has("#qrel", /산업 진단: 수소.*수소 분야 기사.*테마: 수소에너지.*종목 감시: 플러그 파워.*시세: 시험 수소/); await p.waitForFunction(() => !/찾는 중/.test(document.querySelector("#qrel").textContent)); const rel = await text("#qrel");
    assert.doesNotMatch(rel, /정책·규제·관세|필수소비재|찾는 중/); assert.match(await text("[data-qback]"), /검색 전 화면/);
    // 관련 항목을 눌러도 검색어와 줄은 남고, 내용만 아래에서 바뀌어요
    const keep = async (sel) => { assert.equal(await p.inputValue("#q"), "수소"); assert.match(await text("#qrel"), /산업 진단: 수소.*시세: 시험 수소/s); assert.equal(await p.getAttribute(`[data-qr^="${sel}"]`, "aria-pressed"), "true"); assert.equal(await p.locator("#nfil").isVisible(), true); };
    const pages = browser.contexts()[0].pages().length;
    await click('[data-qr^="theme|"]'); await has("#nttl", /국내 테마/); await has("#tst", /수소에너지.*시험수소/); await keep("theme|"); assert.equal(await p.getAttribute('#filters [data-c="theme"]', "aria-pressed"), "true");
    await click('[data-qr^="ind|"]'); await has("#nttl", /산업 흐름/); await has("#ind", /수소/); await keep("ind|"); assert.equal(await p.locator("#thm").isVisible(), false);
    await click('[data-qr^="trk|"]'); await has("#trk", /플러그 파워/); await keep("trk|");
    await click('[data-qr^="mkt|"]'); await has("#qpan", /시험 수소/); assert.doesNotMatch(await text("#qpan"), /필수소비재/); await keep("mkt|"); assert.equal(await p.locator("#news").isVisible(), false);
    await click('[data-qr^="news|"]'); await has("#news", /수소차/); await keep("news|"); assert.equal(await p.locator("#qpan").isVisible(), false);
    await click("[data-qr0]"); assert.equal(await p.getAttribute("[data-qr0]", "aria-pressed"), "true"); assert.match(await text("#nttl"), /투자\+일반 모두$/);
    await click('[data-qr^="theme|"]'); await p.fill("#q", "수소차"); await has("#news", /수소차/); assert.equal(await p.locator("#thm").isVisible(), false);
    await p.fill("#q", "수소"); await click('[data-qr^="theme|"]'); await click("[data-qback]"); await has("#nttl", /정책·규제·관세/); assert.equal(await p.inputValue("#q"), "");
    await p.fill("#q", "관세"); await click('[data-qr="gl|"]'); await has("#qpan", /경제용어.*관세.*읽는 법/); assert.equal(browser.contexts()[0].pages().length, pages);
    await go("gauge"); assert.equal(await p.inputValue("#q"), ""); assert.equal(await p.locator("#nfil").isVisible(), false); // 왼쪽 메뉴로 옮기면 검색이 끝나요
    await p.fill("#q", "관세"); await has("#qrel", /정책·규제·관세 레이더.*용어: 관세/); await p.fill("#q", "리플"); await has("#qrel", /코인 추적_1종/); assert.doesNotMatch(await text("#qrel"), /금리플러스/); await p.fill("#q", "PER"); await has("#qrel", /용어: PER/); await p.fill("#q", "ㅋㅋㅋ"); await has("#qrel", /항목이 없어요/);
    // 시세: 띄어쓰기를 가리지 않고, 다른 시장에만 있으면 알려 주고 옮겨요
    await click('[data-seg="kr"]'); await type("#fq", "sk 하이닉스"); await has("#mkt", /SK하이닉스/);
    await click('[data-seg="wcoin"]'); await type("#fq", "삼성전자"); await has("#mkt", /다른 시장에 1개/); await click("[data-fqall]"); await has("#mkt", /005930/); assert.equal(await p.inputValue("#fq"), "삼성전자");
    // 테마
    await go("theme"); await type("#tqi", "고대역폭메모리"); await has("#tbody", /테마 1개/); await click(".tqr [data-tt]"); await has("#tst", /고대역폭 메모리.*SK하이닉스/); assert.match(await text(".tqr"), /테마 1개/); assert.equal(await p.inputValue("#tqi"), "고대역폭메모리"); // 눌러도 찾은 목록이 남아요
    await type("#tqi", "SK 하이닉스"); await has("#tbody", /종목 1개/); assert.equal(await p.$("#tst"), null);
    // 종목 감시·투자검토: 짧은 코드가 맨 위, 3분마다 다시 그려도 치던 글자와 커서가 남아요
    for (const [c, open, q, box] of [["track", "[data-wtadd]", "#wtq", "#wtres"], ["review", "[data-rvadd]", "#rvq", "#rvres"]]) {
      await go(c); await p.waitForSelector(open, { state: "attached" }); await click(open); await type(q, "F");
      assert.match(await p.textContent(box + " .wpick"), /포드 모터/);
      await type(q, "SK 하이닉스"); assert.match(await text(box), /SK하이닉스/);
      await p.focus(q); const old = await p.$(q);
      await p.evaluate((c) => document.querySelector(`#filters [data-c="${c}"]`).click(), c);
      await p.waitForFunction(([q, o]) => document.querySelector(q) !== o, [q, old]);
      assert.deepEqual(await p.evaluate((q) => [document.querySelector(q).value, document.activeElement === document.querySelector(q)], q), ["SK 하이닉스", true]);
      assert.match(await text(box), /SK하이닉스/);
      // 한글을 조합하는 중에는 다시 그리지 않고, 끝나면 그려요
      const live = await p.$(q); await p.evaluate((q) => document.querySelector(q).dispatchEvent(new Event("compositionstart", { bubbles: true })), q);
      await go(c); assert.equal(await p.evaluate(([q, o]) => document.querySelector(q) === o, [q, live]), true);
      await p.evaluate((q) => document.querySelector(q).dispatchEvent(new Event("compositionend", { bubbles: true })), q);
      await p.waitForFunction(([q, o]) => document.querySelector(q) !== o, [q, live]); assert.equal(await p.inputValue(q), "SK 하이닉스");
    }
    // 지분구조·회사 프로필: 이름 일부, 여러 곳, 없음
    for (const [c, q, d] of [["own", "#oq", "#odet"], ["profile", "#pq", "#pdet"]]) {
      const box = `#${c === "own" ? "own" : "prf"} .oqm`;
      await go(c); await type(q, "다라"); await p.press(q, "Enter"); await has(d, /다라바이오/);
      await type(q, "가나"); await p.press(q, "Enter"); await has(box, /2곳 중에서.*가나전자.*가나화학/); await click(`${box} button:last-child`); await has(d, /가나화학/); assert.equal(await p.inputValue(q), "가나"); assert.match(await text(box), /2곳 중에서.*가나전자.*가나화학/);
      await click(`${box} button`); await has(d, /가나전자/); assert.equal(await p.getAttribute(`${box} button`, "aria-pressed"), "true"); // 고른 뒤에도 목록이 남아 이어서 눌러요
      await type(q, "없는회사"); await p.press(q, "Enter"); await has(box, /없는회사.*3곳에는 없어요/);
    }
    assert.deepEqual(errors, []);
    // 용어사전
    await p.goto(base + "/glossary.html"); await p.waitForFunction(() => /PER/.test(document.body.innerText)); await p.fill("#q", "ㄱㅈㄱㄹ"); await p.waitForFunction(() => /기준금리/.test(document.body.innerText));
  } finally { await browser.close(); server.close(); }
});
