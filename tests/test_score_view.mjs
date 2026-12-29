// 🎯 판정 성적 화면 회귀 테스트 (2026-12-29 사용자 요청: 표는 촘촘하게, 검토·관찰 설명은 자세히).   node --test tests/test_score_view.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";

let chromium = null;
try { ({ chromium } = createRequire(import.meta.url)("playwright")); } catch { /* 브라우저가 없는 곳에서는 건너뛰어요 */ }
const html = readFileSync(new URL("../docs/index.html", import.meta.url), "utf8");
const AT = "2026-12-29T07:07:30+00:00", src = { as_of_timestamp: AT, max_age_hours: 96, source_tier: "aggregator_api", source_url: "https://m.stock.naver.com/" };
const call = (cat, key, name, label, ret, bench, o = {}) => ({ id: `${cat}:${key}:2026-12-13T23:00`, cat, key, name, mk: key.split(":")[0], label, at: "2026-12-13T23:00:00+09:00", backfilled: true, bench_name: "코스닥",
  r: ret == null ? {} : { 5: { from: "2026-12-11", to: "2026-12-18", ret, bench, ex: +(ret - bench).toFixed(2) } }, ...o });
const none = { n: 0, med: null, ex_med: null, beat: null, n_ex: 0, small: true };
const CALLS = [call("review", "kr:000001", "견본전자", "검토", -5.6, -2), call("review", "kr:000002", "새싹바이오", "관찰", 23.2, 5.5), call("review", "kr:000003", "기다림", "관찰", null), call("review", "kr:000009", "남의종목", "관찰", -10, 5.5),
  call("techins", "kr:000009", "남의종목", "수급 약화 경계", 2, 5)];
const SCORE = { updated: AT, ...src, steps: [5, 20, 60], min_n: 10, missing: [], calls: CALLS, due: { [CALLS[2].id]: { 5: "2027-01-05", 20: "2027-01-26" }, [CALLS[0].id]: { 20: "2027-01-13" } },
  summary: { review: { 관찰: { n_all: 3, 5: { n: 2, med: 6.6, ex_med: 1.1, beat: 1, n_ex: 2, small: true }, 20: none, 60: none }, 검토: { n_all: 1, 5: { n: 1, med: -5.6, ex_med: -3.6, beat: 0, n_ex: 1, small: true }, 20: none, 60: none } },
    techins: { "수급 약화 경계": { n_all: 1, 5: { n: 1, med: 2, ex_med: -3, beat: 0, n_ex: 1, small: true }, 20: none, 60: none } } } };
const card = (name, status) => ({ name, mk: "kr", code: "000001", theme: "t", status, why: "까닭 글이에요.", now: "지금 글이에요.", buy_if: [{ t: "흑자 전환", met: true, note: "확인" }, { t: "수주 증가", met: null, note: "" }], quit_if: [{ t: "적자 확대", met: false, note: "" }],
  log: [{ d: "2026-12-27", note: "나중에 확인한 말" }, { d: "2026-12-13", note: "시작할 때 적은 말" }], t: AT, by: "x" });
const DATA = { "/score.json": SCORE, "/review.json": { updated: AT, items: [], watch: [], hold: [], markets: {}, rules: [] }, "/review_ai.json": { updated: AT, themes: [], cards: { "kr:000001": card("견본전자", "검토"), "kr:000002": card("새싹바이오", "관찰"), "kr:000003": card("기다림", "관찰") } } };

test("판정마다 뜻·정하는 법·흐름·판단이 있고 권유 말투가 없음", () => {
  const g = html.slice(html.indexOf("const SC_G={"), html.indexOf("const scOpen="));
  const G = new Function(g + ";return SC_G")();
  for (const l of ["투자 가능", "검토", "관찰", "보류", "조건 모두 통과", "공시 확인 대기", "조건 점검 구간", "수급 약화 경계"]) {
    const x = G[l]; assert.ok(x && x.head && x.mean && x.rule && x.judge && x.flow.length >= 2, l);
    assert.ok(x.flow.every((f) => f.when && f.then), l);
  }
  assert.doesNotMatch(g, /사세요|파세요|매수하|매도하|추천|(?:줄이|늘리|기다리|피하)세요/);
});

test("판정 성적 화면", { skip: chromium ? false : "playwright 없음", timeout: 90000 }, async () => {
  const types = { html: "text/html", js: "text/javascript", json: "application/json" };
  const server = createServer((q, res) => {
    const path = decodeURIComponent(q.url.split("?")[0]);
    try { const b = DATA[path] ? JSON.stringify(DATA[path]) : readFileSync(new URL(`../docs${path}`, import.meta.url)); res.setHeader("content-type", `${types[path.split(".").pop()] || "text/plain"}; charset=utf-8`); res.end(b); }
    catch { res.statusCode = 404; res.end(); }
  });
  await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
  const browser = await chromium.launch(), errors = [];
  try {
    for (const width of [1600, 1101, 390]) {
      const p = await browser.newPage({ viewport: { width, height: 900 } }); p.setDefaultTimeout(10000); p.on("pageerror", (e) => errors.push(e.message));
      await p.addInitScript(() => { localStorage.setItem("abseen", "1"); });
      await p.route(/^https?:\/\/(?!localhost)/, (r) => r.abort());
      await p.goto(`http://localhost:${server.address().port}/index.html`); await p.waitForSelector('[data-c="review"]', { state: "attached" });
      await p.evaluate(() => document.querySelector('[data-c="review"]').click());
      await p.waitForSelector("#rvw .scbox", { state: "attached" }); await p.waitForSelector("#rvw .rvcard");
      await p.evaluate(() => document.querySelector("#rvw .scbox>summary").click());
      await p.waitForSelector("#rvw .scsum");
      const txt = await p.innerText("#rvw .scbox");
      // 요약 표: 단계 순서, 새 칸, 안 나온 기간은 다음 결과 칸에
      assert.deepEqual(await p.$$eval(".scsum tbody tr td:first-child", (T) => T.map((t) => t.textContent)), ["검토", "관찰"]);
      assert.match(await p.innerText(".scsum tbody tr:nth-child(2)"), /3건.*5일 · 2건.*\+6\.6%.*\+1\.1%p.*1\/2건.*50%.*\+23\.2%.*새싹바이오.*-10\.0%.*20일 1\/26 예상 · 60일 아직/s);
      // 종목마다 검토·관찰 표시 (2026-12-29 사용자 요청): 표의 이름 옆과 가장 좋은 곳·나쁜 곳
      assert.deepEqual(await p.$$eval("#rvw .sct tr.scr td.nm .sttag", (T) => T.map((t) => t.textContent)), ["검토", "관찰", "관찰"]);
      assert.ok(await p.locator(".scsum td .sttag").count() >= 2);
      // 설명: 성적표 자체와 단계마다
      assert.match(txt, /이 성적표는 무엇인가요.*시장 전체의 오르내림을 뺀.*가운데 값.*기록하는 방법/s);
      assert.match(txt, /어떻게 정하나.*분기 실적과 공시를 읽고/s); assert.match(txt, /2건뿐이라 한두 종목의 움직임에 좌우돼요/);
      // 내 목록에 없는 종목 이름은 보이지 않고 합계에만
      assert.doesNotMatch(txt, /남의종목/); assert.match(txt, /내 목록에 없는 1건은 합계에만/);
      // 누른 줄만 펼쳐짐
      const shown = () => p.$$eval("tr.scd", (T) => T.filter((t) => t.offsetParent).length);
      assert.equal(await shown(), 0);
      const y = await p.evaluate(() => { const b = document.querySelector('tr[data-scx*="000002"] button'); b.scrollIntoView({ block: "center" }); return b.getBoundingClientRect().top; });
      await p.evaluate(() => document.querySelector('tr[data-scx*="000002"] button').click()); assert.equal(await shown(), 1);
      assert.ok(Math.abs(await p.evaluate(() => document.querySelector('tr[data-scx*="000002"] button').getBoundingClientRect().top) - y) < 3, "누른 줄이 제자리에 있어야 해요");
      const d = await p.innerText('tr[data-scx*="000002"]+tr');
      assert.match(d, /12월 11일 종가에서 5거래일 뒤인 12월 18일 종가까지 23\.2% 올랐어요.*코스닥 등락은 \+5\.5%라서 시장보다 17\.7%포인트 높았어요/s);
      assert.match(d, /판정할 때 적은 말.*시작할 때 적은 말.*그 뒤 확인한 것.*나중에 확인한 말.*흑자 전환.*적자 확대/s);
      // 다시 그려도 펼친 줄은 그대로, 옆으로 넘치지 않음
      await p.evaluate(() => renderReview()); assert.equal(await shown(), 1);
      await p.waitForTimeout(300);
      assert.deepEqual(await p.evaluate(() => { const b = document.querySelector(".scbox"), R = b.getBoundingClientRect().right; return [...b.querySelectorAll("td,p,li,dd")].filter((e) => e.offsetParent && e.getBoundingClientRect().right > R + 1).map((e) => e.textContent.slice(0, 40)); }), [], `넘침 ${width}`);
      if (process.env.SHOT) await (await p.$(".scbox")).screenshot({ path: `${process.env.SHOT}/fx-${width}.png` });
      await p.close();
    }
    assert.deepEqual(errors, []);
  } finally { await browser.close(); server.close(); }
});
