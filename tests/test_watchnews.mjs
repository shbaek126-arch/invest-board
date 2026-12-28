// ★ 관심종목 뉴스에 코인 기사만 나오던 문제와 뉴스 여러 개 고르기 회귀 테스트 (2026-12-27).   node --test tests/test_watchnews.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";

let chromium = null;
try { ({ chromium } = createRequire(import.meta.url)("playwright")); } catch { /* 브라우저가 없는 곳에서는 건너뛰어요 */ }
const NOW = "2026-12-27T03:00:00Z", ago = (h) => new Date(Date.parse(NOW) - h * 36e5).toISOString();
const WORDS = "가격 규제 발행 거래소 채굴 지갑 보안 소각 상장 결제 은행 펀드 세금 해킹 수수료".split(" ");
const art = (n, h, title, market) => ({ id: "rss:" + n, time: ago(h), title, summary: "", source: "시험신문", url: "https://a.example/" + n, market });
const wn = (n, h, t, subj = 1) => ({ t, u: "https://a.example/w" + n, s: "시험신문", time: ago(h), sent: 0, subj });
const wi = (id, type, name, adm, news) => ({ id, name, type, status: "current", chg: { "1d": 1 }, trend: {}, signals: [], disc: [], chart: [], news, cfg: { id, type, name, ...(adm ? { adm: true } : {}) } });
const DATA = {
  "/config.json": { relay: "" }, "/topic_news.json": { items: [] },
  "/news.json": { updated: NOW, sources: [], items: [...WORDS.map((w, i) => art(i, i / 10, `비트코인 ${w} 소식 ${i}번째 ${w}${i}`, "가상자산")),
    art(50, 5, "산업활동 트리플 감소", "국내주식"), art(51, 5, "통계 리플레이 청년 미혼", "국내주식"), art(52, 5, "리플 소송 마무리", "가상자산"), art(53, 6, "코스피 마감", "국내주식"), ...["수소차 보조금 확정", "서울 대설주의보", "공시 제도 개편"].map((t, i) => ({ ...art(60 + i, 7 + i, t, "경제"), breaking: true }))] },
  "/market/kr.json": { updated: NOW, rows: [["000001", "작은회사", "P", 100, 1, 5], ["000002", "친구회사", "P", 100, 1, 5], ["000003", "별표회사", "P", 100, 1, 5]] },
  "/market/us.json": { updated: NOW, rows: [["PLUG.O", "PLUG", "플러그 파워", "Plug Power Inc.", "NASDAQ", 10, 1, "1억원"]] },
  "/market/coins.json": { rows: [["KRW-BTC", "비트코인", "Bitcoin"], ["KRW-XRP", "엑스알피(리플)", "XRP"]] },
  "/watch.json": { updated: NOW, start: "2026-12-04", items: [
    wi("000001", "kr", "작은회사", true, [wn(1, 80, "작은회사 새 공장 착공"), wn(2, 81, "이름만 스친 기사", 0), wn(3, 24 * 9, "작은회사 아흐레 전 기사")]),
    wi("PLUG.O", "us", "플러그 파워", true, [wn(4, 90, "Plug Power sells liquefier")]),
    wi("000002", "kr", "친구회사", false, [wn(5, 70, "친구회사 수주 소식")])] },
};
const track = { boss: [["000001", "kr", "작은회사"], ["PLUG.O", "us", "플러그 파워"]], friend: [["000002", "kr", "친구회사"]], newbie: [] };

test("관심종목 뉴스에 내 주식 기사가 함께 보여요", { skip: chromium ? false : "playwright 없음", timeout: 90000 }, async () => {
  const types = { html: "text/html", js: "text/javascript", json: "application/json" };
  let me = "boss", stars = null, down = false;
  const server = createServer((req, res) => {
    const path = req.url.split("?")[0], js = (j) => { res.setHeader("content-type", "application/json; charset=utf-8"); res.end(JSON.stringify(j)); };
    if (path === "/api/me") return js({ id: me, admin: me === "boss" });
    if (path === "/api/watch") return js(req.method === "GET" ? { list: stars } : { ok: true });
    if (path === "/api/track") return js({ start: "2026-12-04", current: track[me].map(([id, type, name]) => ({ id, name, type, since: "2026-12-04" })), past: [] });
    if (down && path === "/watch.json") { res.statusCode = 404; return res.end(); }
    try { const body = DATA[path] ? JSON.stringify(DATA[path]) : readFileSync(new URL(`../docs${path}`, import.meta.url)); res.setHeader("content-type", `${types[path.split(".").pop()] || "text/plain"}; charset=utf-8`); res.end(body); }
    catch { res.statusCode = 404; res.end(); }
  });
  await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
  const browser = await chromium.launch(), url = `http://127.0.0.1:${server.address().port}/index.html`;
  const open = async (id, want) => {
    me = id; const c = await browser.newContext({ viewport: { width: 1600, height: 950 } }), p = await c.newPage(); p.errs = []; await p.addInitScript(() => localStorage.setItem("abseen", "1")); /* 첫 안내 팝업은 이미 본 것으로 */ p.on("pageerror", (e) => p.errs.push(e.message));
    await p.clock.setFixedTime(new Date(NOW)); await p.route(/^https?:\/\/(?!127\.0\.0\.1)/, (r) => r.abort());
    await p.goto(url); await p.waitForSelector('#filters [data-c="watch"]', { state: "attached" });
    await p.evaluate(() => document.querySelector('#filters [data-c="watch"]').click());
    await p.waitForFunction((w) => document.querySelector("#news").textContent.includes(w), want, { timeout: 15000 }).catch(async () => assert.fail(`${id}: '${want}' 없음 · ${(await p.textContent("#news")).slice(0, 600)}`));
    return [p, await p.textContent("#news")];
  };
  try {
    // ★ 는 처음 그대로(코인뿐)여도 감시 목록의 주식 기사가 코인보다 먼저 나와요
    let [p, t] = await open("boss", "작은회사 새 공장");
    assert.match(t, /작은회사 새 공장.*Plug Power sells.*비트코인/s);
    assert.doesNotMatch(t, /이름만 스친|아흐레 전|친구회사|코스피 마감|트리플|리플레이/);
    // 단추 숫자와 목록이 맞고, 시장을 고르면 그 시장만
    assert.match(await p.textContent(".wnb"), /모두 18국내주식 1미국주식 1가상자산 16/);
    await p.click('.nmore [data-wmk="coin"]'); t = await p.textContent("#news"); assert.doesNotMatch(t, /작은회사/); assert.match(t, /채굴 소식.*리플 소송/s); assert.doesNotMatch(t, /트리플|리플레이/); assert.equal(await p.locator("#news tr:not(.wnb)").count(), 16);
    await p.click('.wnb [data-wmk="kr"]'); assert.equal(await p.locator("#news tr:not(.wnb)").count(), 1);
    // 투자·일반·뉴스분야를 똑같이 여러 개 켜고 꺼요. 더 고르면 기사가 늘고, 고른 조합이 제목과 그 아래에 보여요
    const click = (q) => p.evaluate((q) => document.querySelector(q).click(), q), rows = () => p.locator("#news tr").count(), on = () => p.$$eval("#filters button[aria-pressed=true]", (L) => L.map((x) => x.dataset.c || x.dataset.topic));
    await click('#filters [data-c="all"]'); await click('#filters [data-c="breaking"]'); assert.deepEqual(await on(), ["breaking"]); assert.equal(await rows(), 3); assert.equal(await p.locator("#nfil").isVisible(), false);
    await click('#filters [data-topic="수소·모빌리티"]'); assert.equal(await rows(), 3); // 겹치는 기사만 남기지 않아요
    await click('#filters [data-c="국내주식"]'); assert.equal(await rows(), 6); assert.deepEqual(await on(), ["breaking", "국내주식", "수소·모빌리티"]);
    assert.match(await p.textContent("#nttl"), /뉴스 · 속보 \+ 국내주식 \+ 수소·모빌리티/); assert.match(await p.textContent("#nfil"), /함께 보는 중속보 ✕국내주식 ✕수소·모빌리티 ✕하나라도 해당하는 기사 6건/);
    await click('#nfil [data-c="국내주식"]'); assert.equal(await rows(), 3); await click('#filters [data-c="국내주식"]');
    await p.reload(); await p.waitForFunction(() => document.querySelectorAll("#news tr").length === 6); // 새로 열어도 고른 것이 남아요
    await click('#filters [data-c="watch"]'); await p.waitForFunction(() => document.querySelector("#news").textContent.includes("작은회사 새 공장")); assert.match(await p.textContent("#news"), /비트코인.*코스피 마감/s);
    await click('#filters [data-c="gen"]'); assert.deepEqual(await on(), ["gen"]); assert.equal(await rows(), 3); assert.equal(await p.locator("#nfil").isVisible(), false); // 전체를 누르면 모두 풀려요
    await click('#filters [data-c="경제"]'); await click('#filters [data-c="경제"]'); assert.deepEqual(await on(), ["all"]); // 하나 남은 것을 빼면 전체
    await click('#filters [data-topic="수소·모빌리티"]'); assert.equal(await p.textContent("#nttl"), "뉴스분야 · 수소·모빌리티"); assert.equal(await rows(), 1); // 일반뉴스에 실린 기사도
    await click('#filters [data-c="breaking"]'); await click("#nfil [data-nunt]"); assert.deepEqual(await on(), ["all"]);
    assert.doesNotMatch(await p.textContent("#stat"), /새 기사를 못 받음/);
    assert.deepEqual(p.errs, []);
    // 다른 아이디: 자기 종목만
    [p, t] = await open("friend", "친구회사 수주"); assert.doesNotMatch(t, /작은회사|Plug/);
    // 주식이 하나도 없는 아이디는 왜 코인만 나오는지 적어요
    [p, t] = await open("newbie", "주식이 없어서"); assert.doesNotMatch(t, /작은회사|친구회사|Plug/);
    // ★만 누른 종목은 기사가 없으면 까닭을 적어요
    stars = ["kr:000003", "coin:KRW-BTC"]; [p, t] = await open("newbie", "찾지 못한 종목"); assert.match(t, /별표회사: ★만 누른 종목/); assert.doesNotMatch(t, /주식이 없어서/);
    // 종목별 기사를 못 받으면 못 받았다고 적어요
    down = true; [p, t] = await open("boss", "못 받았어요"); assert.match(t, /비트코인/); assert.deepEqual(p.errs, []);
  } finally { await browser.close(); server.close(); }
});
