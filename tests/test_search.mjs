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
const W = (id, name, o = {}) => ({ id, type: "kr", name, last: 100, date: "2026-12-23", chg: { "1d": 1, "5d": 2, "20d": 3, "60d": -4, "250d": 5 }, trend: { label: "상승 추세", from_hi: -3, from_lo: 9 }, signals: [], moves: [], chart: [], news: [], disc: [], reports: [], ...o });
const DATA = {
  "/news.json": { updated: "2026-12-23T12:30:00Z", sources: [], items: [art(1, "수소 트램 사업 확정"), art(2, "수소차 판매 늘어"), art(3, "한은, 기준금리 동결")] },
  // 실제 감시 목록(12곳까지)을 읽으면 목록이 꽉 찼을 때 추가 단추가 꺼져서 시험이 실패해요. 그래서 시험용 목록을 써요
  "/watch.json": { updated: "2026-12-23T12:30:00Z", start: "2026-12-04", items: [W("PLUG.O", "플러그 파워", { type: "us", status: "current" })] },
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
    // 실제 감시 목록이 한도(12개)까지 차면 '종목 추가' 단추가 꺼져서 시험이 멈춰요. 시험용 목록을 써요
    await p.route("**/api/track", (r) => r.fulfill({ json: { start: "2026-12-23", current: [{ id: "PLUG", type: "us", name: "플러그 파워" }], past: [] } }));
    await p.goto(base + "/index.html");
    const click = (q) => p.evaluate((q) => document.querySelector(q).click(), q), text = (q) => p.evaluate((q) => document.querySelector(q)?.textContent || "", q);
    const type = async (q, v) => { await p.waitForSelector(q, { state: "attached" }); await p.fill(q, v); };
    const has = (q, rx) => p.waitForFunction(([q, s]) => new RegExp(s, "s").test(document.querySelector(q)?.textContent || ""), [q, rx.source], { timeout: 5000 }).catch(async () => assert.fail(`${q}: ${rx} 없음 · ${(await text(q)).slice(0, 200)}`));
    const go = (c) => click(`#filters [data-c="${c}"]`);
    // 뉴스: 낱말을 띄어 써도 찾고, 모두 들어간 기사만
    await p.waitForSelector("#filters [data-c]", { state: "attached" }); await go("every"); await has("#news", /기준금리/); await type("#q", "트램 수소"); await has("#nttl", /트램 수소/); await has("#news", /수소 트램 사업/); assert.doesNotMatch(await text("#news"), /수소차/);
    assert.deepEqual(await p.$$eval("#news mark", (L) => L.map((x) => x.textContent)), ["수소", "트램"]);
    // 검색어와 이어지는 항목: 이름·분야가 맞는 것만, 보던 화면 이름은 넣지 않아요
    await go("policy"); await p.fill("#q", "수소"); await has("[data-qback]", /검색 전 화면/); await has("#qrel", /산업 진단: 수소.*수소 분야 기사.*테마: 수소에너지.*종목 감시: 플러그 파워.*시세: 시험 수소/); await p.waitForFunction(() => !/찾는 중/.test(document.querySelector("#qrel").textContent)); const rel = await text("#qrel");
    assert.doesNotMatch(rel, /정책·규제·관세|필수소비재|찾는 중/); assert.match(await text("[data-qback]"), /검색 전 화면/);
    // 관련 항목을 눌러도 검색어와 줄은 남고, 내용만 아래에서 바뀌어요
    const keep = async (sel) => { assert.equal(await p.inputValue("#q"), "수소"); assert.match(await text("#qrel"), /산업 진단: 수소.*시세: 시험 수소/s); assert.equal(await p.getAttribute(`[data-qr^="${sel}"]`, "aria-pressed"), "true"); assert.equal(await p.locator("#nfil").isVisible(), true); };
    const pages = browser.contexts()[0].pages().length;
    await click('[data-qr^="theme|"]'); await has("#nttl", /국내 테마/); await has("#tst", /수소에너지.*시험수소/); await keep("theme|"); assert.equal(await p.getAttribute('#filters [data-c="theme"]', "aria-pressed"), "true");
    await click('[data-qr^="ind|"]'); await has("#nttl", /산업 흐름/); await has("#ind", /수소/); await keep("ind|"); assert.equal(await p.locator("#thm").isVisible(), false);
    await click('[data-qr^="trk|"]'); await has("#trk", /플러그 파워/); await keep("trk|");
    await click('[data-qr^="mkt|"]'); await has("#qpan", /시험 수소/); assert.doesNotMatch(await text("#qpan"), /필수소비재/); await keep("mkt|"); assert.equal(await p.locator("#news").isVisible(), false);
    await click('[data-qr^="news|"]'); await has("#news", /수소차/); await keep("news|"); assert.equal(await p.locator("#qpan").isVisible(), false);
    await click("[data-qr0]"); assert.equal(await p.getAttribute("[data-qr0]", "aria-pressed"), "true"); assert.match(await text("#nttl"), /'수소' 검색 결과$/);
    await click('[data-qr^="theme|"]'); await p.fill("#q", "수소차"); await has("#nttl", /'수소차' 검색 결과/); await has("#news", /수소차/); assert.equal(await p.locator("#thm").isVisible(), false);
    await p.fill("#q", "수소"); await has("#qrel", /테마: 수소에너지/); await click('[data-qr^="theme|"]'); await click("[data-qback]"); await has("#nttl", /정책·규제·관세/); assert.equal(await p.inputValue("#q"), "");
    await p.fill("#q", "관세"); await has("#qrel", /용어: 관세/); await click('[data-qr="gl|"]'); await has("#qpan", /경제용어.*관세.*읽는 법/); assert.equal(browser.contexts()[0].pages().length, pages);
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

// 2026-12-29 사용자 요청: 검색하면 회사 분석·흐름·관련 뉴스와 그 밖의 관련 내용이 한 화면에 아래로 이어져요
const ALL = {
  ...DATA,
  "/news.json": { updated: "2026-12-23T12:30:00Z", sources: [], items: [art(1, "시험바이오 새 공장 착공", "국내주식"), ...Array.from({ length: 14 }, (_, i) => art(100 + i, `시험바이오 소식 ${"가나다라마바사아자차카타파하"[i].repeat(6)}`, "국내주식")), art(3, "한은, 기준금리 동결")] },
  "/market/kr.json": { updated: "2026-12-23T12:30:00Z", rows: [["930001", "시험바이오", "Q", 1234, 2.5, 5], ["930002", "남의종목", "Q", 100, 1, 5], ["930003", "나란히전자", "P", 100, 1, 5], ["930004", "나란히화학", "P", 100, 1, 5]] },
  "/watch.json": { updated: "2026-12-23T12:30:00Z", items: [W("930001", "시험바이오", { news: [{ t: "시험바이오 특허 등록", u: "https://a.example/w1", s: "시험일보", time: "2026-12-22T01:00:00Z", subj: 1 }], disc: [{ d: "2026-12-20", t: "단일판매ㆍ공급계약체결", u: "https://dart.fss.or.kr/x" }] }), W("930002", "남의종목", { news: [{ t: "남의종목 비밀 소식", u: "https://a.example/w2", s: "시험일보", time: "2026-12-22T01:00:00Z", subj: 1 }] })] },
  "/profile.json": { updated: "2026-12-23T10:00:00+09:00", items: [{ mk: "kr", code: "930001", name: "시험바이오", fin_y: [], fin_q: [], events: [], sum: { rev: 1e11, rev_g: 10, opm: 20, staff: 50 } }] },
  "/profile_ai.json": { items: { "kr:930001": { t: "2026-12-22T10:00:00+09:00", one_line: "주사약을 만드는 시험 회사예요.", products: [{ name: "주사약", share: 90, verdict: "잘 팔림" }], good: ["수출이 늘어요"], watch: ["한 제품에 기대요"] } } },
  "/bio_news.json": { items: [{ id: "b1", title: "시험바이오 임상 결과 발표", source: "시험바이오신문", time: "2026-12-21T01:00:00Z", source_url: "https://a.example/b1" }] },
  "/industry_ai.json": { items: { "바이오·제약": { name: "바이오·제약", topics: [], updated_at: "2026-12-22T10:00:00+09:00", verdict: { state: "확대", text: "커지고 있어요." }, answer: "시험바이오가 새 공장을 지어 생산을 늘리고 있어요.", drivers: [], sources: {}, history: [], gaps: [] } }, catalog: [] },
  "/coin_pool.json": { items: {} }, "/coin_track.json": { items: {} },
};
test("검색하면 관련된 내용이 모두 한 화면에 이어져요", { skip: chromium ? false : "playwright 없음", timeout: 90000 }, async () => {
  let login = false;
  const server = createServer((req, res) => {
    const path = req.url.split("?")[0];
    // 로그인한 화면: 감시 목록(api/track)이 watch.json 보다 먼저 와 있어요. 그때도 종목별 기사와 신호를 받아야 해요 (2026-12-29 알테오젠 뉴스가 7건만 보인 일)
    if (login && (path === "/api/me" || path === "/api/track")) { res.setHeader("content-type", "application/json"); res.end(JSON.stringify(path === "/api/me" ? { id: "boss", admin: true } : { start: "2026-12-01", current: [{ id: "930001", type: "kr", name: "시험바이오" }], past: [] })); return; }
    try {
      const body = ALL[path] ? JSON.stringify(ALL[path]) : readFileSync(new URL(`../docs${path}`, import.meta.url));
      res.setHeader("content-type", `${{ html: "text/html", js: "text/javascript", json: "application/json" }[path.split(".").pop()] || "text/plain"}; charset=utf-8`); res.end(body);
    } catch { res.statusCode = 404; res.end(); }
  });
  await new Promise((ok) => server.listen(0, "localhost", ok));
  const browser = await chromium.launch(), base = `http://localhost:${server.address().port}`;
  try {
    for (const [width, on] of [[1920, true], [1920, false], [390, false]]) {
      login = on;
      const ctx = await browser.newContext({ viewport: { width, height: 900 } }), p = await ctx.newPage(), errors = [];
      await ctx.addInitScript(() => localStorage.setItem("abseen", "1"));
      p.on("pageerror", (e) => errors.push(e.message)); await p.route(/^https?:\/\/(?!localhost)/, (r) => r.abort()); await p.goto(base + "/index.html");
      await p.waitForSelector("#news tr.w, #news td.h", { state: "attached" });
      const click = (q) => p.evaluate((q) => document.querySelector(q).click(), q), text = (q) => p.evaluate((q) => [...document.querySelectorAll(q)].map((x) => x.textContent).join(" "), q);
      const has = (q, rx) => p.waitForFunction(([q, s]) => new RegExp(s, "s").test([...document.querySelectorAll(q)].map((x) => x.textContent).join(" ")), [q, rx.source], { timeout: 6000 }).catch(async () => assert.fail(`${width} ${q}: ${rx} 없음 · ${(await text(q)).slice(0, 300)}`));
      if (width < 1100) await click("#qbtn");
      await click('#filters [data-c="국내주식"]'); await p.fill("#q", "시험바이오");
      if (login) await p.waitForTimeout(300); await has("#sa-firm", /주사약을 만드는 시험 회사/); await has("#sa-trend", /상승 추세/); await has("#sa-disc", /공급계약/); await has("#sa-ind", /새 공장을 지어/); await has("#newstb", /관련 뉴스.*17건/);
      // 차례: 회사 분석 → 흐름 → 관련 뉴스 → 나머지
      const order = await p.evaluate(() => ["#sa-firm", "#sa-trend", "#newstb", "#newst", "#sa-disc", "#sa-ind"].map((q) => document.querySelector(q).getBoundingClientRect().top)); assert.deepEqual(order, [...order].sort((a, b) => a - b));
      assert.equal(await p.locator("#news tr:not(.nmore):not(.dup)").count(), 10); await click("[data-nmore]"); assert.match(await text("#news"), /특허 등록.*임상 결과/s); assert.doesNotMatch(await text("#newsgrid"), /남의종목|undefined|NaN/);
      assert.equal(await p.evaluate(() => { const g = document.querySelector("#newsgrid"); return g.scrollWidth <= g.clientWidth + 1 && document.documentElement.scrollWidth <= innerWidth + 1; }), true, `${width}: 옆으로 넘침`);
      // 전체 보기를 눌러도 검색어가 남고, 돌아오면 다시 모아 보여요
      await click('.saa [data-qr^="prf|"]'); await has("#nttl", /회사 프로필/); assert.equal(await p.inputValue("#q"), "시험바이오"); assert.equal(await p.locator("#qpan2").isVisible(), false); await click("[data-qr0]"); await has("#sa-firm", /시험 회사/);
      // 이름이 비슷한 종목이 여럿이면 목록에서 고르고, 없으면 어디에서 찾았는지 적어요
      await p.fill("#q", "나란히"); await has("#sa-mkt", /나란히전자.*나란히화학/); await click('[data-saq="나란히화학"]'); assert.equal(await p.inputValue("#q"), "나란히화학"); await has(".sah", /나란히화학/); await has("#sa-firm", /아직 없어요/);
      await p.fill("#q", "쀍쀍"); await has("#qpan", /찾았지만.*든 내용이 없어요/); assert.equal(await p.locator(".sas").count(), 0);
      await p.fill("#q", ""); await has("#nttl", /국내주식/); assert.equal(await p.locator("#qpan").isVisible() || await p.locator("#qpan2").isVisible() || await p.locator("#newstb").isVisible(), false);
      assert.deepEqual(errors, []); await ctx.close();
    }
  } finally { await browser.close(); server.close(); }
});
