// ⚖️ 가상자산 동향의 안내와 법안 풀이 화면 회귀 테스트 (2026-12-28 사용자 요청).   node --test tests/test_cryptolaws.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";

let chromium = null;
try { ({ chromium } = createRequire(import.meta.url)("playwright")); } catch { /* 브라우저가 없는 곳에서는 건너뛰어요 */ }
const NOW = "2026-12-28T03:00:00Z", LAWS = JSON.parse(readFileSync(new URL("../docs/data/crypto_laws.json", import.meta.url)));
for (const x of [...LAWS.items, LAWS.insight]) x.as_of_timestamp = "2026-12-28T02:00:00Z"; // 예약 작업이 시각을 고쳐도 시험은 그대로
const CRY = { updated: NOW, coins: [], core: [], news: [{ id: "a", title: "디지털자산기본법 소위 상정 불발", url: "https://example.com/a", source: "시험", time: "2026-12-28T01:00:00Z", k: ["법안·규제"], nat: ["한국"], law: ["디지털자산기본법"], coin: [], ops: [] }], days: {}, kr: { px: {}, names: {}, top: [], up: [], down: [], events: [], warn: [], caution: [] }, summary: { lines: ["시장 요약이에요."], signals: [] }, sources: {}, errors: {} };

test("안내는 시장 전체, 법안은 카드로 펼치고 고르기", { skip: chromium ? false : "playwright 없음", timeout: 90000 }, async () => {
  const types = { html: "text/html", js: "text/javascript", json: "application/json" };
  let laws = LAWS;
  const server = createServer((req, res) => {
    const path = req.url.split("?")[0], js = (j, st = 200) => { res.statusCode = st; res.setHeader("content-type", "application/json; charset=utf-8"); res.end(JSON.stringify(j)); };
    if (path === "/api/me") return js({ id: "boss", admin: true });
    if (path.startsWith("/api/")) return js({}, 404);
    if (path === "/crypto.json") return js(CRY);
    if (path === "/data/crypto_laws.json") return laws ? js(laws) : js({}, 404);
    try { const body = readFileSync(new URL(`../docs${path}`, import.meta.url)); res.setHeader("content-type", `${types[path.split(".").pop()] || "text/plain"}; charset=utf-8`); res.end(body); }
    catch { res.statusCode = 404; res.end(); }
  });
  await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
  const browser = await chromium.launch(), errs = [];
  const open = async (view, viewport = { width: 1600, height: 950 }, now = NOW) => {
    const p = await browser.newPage({ viewport }); await p.addInitScript(() => localStorage.setItem("abseen", "1")); /* 첫 안내 팝업은 이미 본 것으로 */ p.on("pageerror", (e) => errs.push(e.message)); await p.clock.setFixedTime(new Date(now));
    await p.route(/^https?:\/\/(?!127\.0\.0\.1)/, (r) => r.abort()); await p.addInitScript((v) => localStorage.setItem("cyview", JSON.stringify(v)), view);
    await p.goto(`http://127.0.0.1:${server.address().port}/index.html`); await p.waitForFunction(() => document.querySelector("#acct")?.textContent.includes("👤") && document.querySelector('#filters [data-c="crypto"]'));
    await p.evaluate(() => document.querySelector('#filters [data-c="crypto"]').click()); await p.waitForSelector("#cyabout"); return p;
  };
  try {
    // 한눈에: 안내가 맨 위에 있고, 코인 추적_1종 내용은 보이지 않고, 막힌 법안이 짧게 나와요
    const p = await open("sum"); await p.waitForSelector("#lwsum");
    assert.equal(await p.$eval("#cry", (b) => b.firstElementChild.id), "cyabout"); assert.match(await p.textContent("#cyabout"), /시장 전체/);
    assert.equal(await p.$eval("#cnv", (e) => e.offsetHeight), 0, "코인 추적_1종 내용이 겹치지 않아요");
    assert.match(await p.textContent("#lwsum"), /막힘·지연 \d+개.*디지털자산기본법/s);
    await p.click('#lwsum [data-cyv="law"]'); await p.waitForSelector("#lwins");
    // 법안 카드: 모두 나오고, 첫 카드가 펼쳐져 있고, 칸이 빠지지 않아요
    assert.equal(await p.$$eval(".lwc", (L) => L.length), LAWS.items.length);
    const T = await p.textContent('[data-lw="kr_dab"]');
    for (const h of ["무슨 법인가요", "가상자산에 미치는 영향", "지금까지 온 길과 남은 일", "왜 막히고 늦어지나요", "통과까지 걸림돌", "이렇게 되면 이렇게 돼요", "판단에 쓰는 법", "다음에 확인할 것", "디지털자산기본법 소위 상정 불발"]) assert.ok(T.includes(h), h);
    assert.match(await p.textContent('[data-lw="us_genius"] .lwnx'), /21일 남음/);
    // 펼칠 때 누른 단추는 그 자리에 있어요
    const y = () => p.$eval('[data-lwo="us_btc"]', (b) => Math.round(b.getBoundingClientRect().top));
    await p.$eval('[data-lwo="us_btc"]', (b) => b.scrollIntoView({ block: "center" })); const y0 = await y(); await p.click('[data-lwo="us_btc"]'); assert.ok(Math.abs(await y() - y0) <= 2); assert.ok((await p.textContent('[data-lw="us_btc"]')).includes("무슨 법인가요"));
    // 단계로 고르기
    await p.click('[data-lwf="soon"]'); assert.equal(await p.$$eval(".lwc", (L) => L.length), LAWS.items.filter((x) => x.st === "soon").length); await p.click('[data-lwf="all"]');
    const say = await p.evaluate(() => lawLines().join(" ")); assert.ok(say.includes("디지털자산기본법") && !/PENDING|https?:/.test(say));
    // 휴대폰에서 모두 펼쳐도 옆으로 넘치지 않아요
    const q = await open("law", { width: 390, height: 844 }); await q.waitForSelector(".lwc"); for (const x of LAWS.items) await q.evaluate((id) => document.querySelector(`[data-lwo="${id}"][aria-expanded="false"]`)?.click(), x.id); assert.equal(await q.$$eval(".lwb", (L) => L.length), LAWS.items.length);
    assert.ok(await q.evaluate(() => [...document.querySelectorAll("#cry .lwc, #cry .lwc *")].every((e) => e.getBoundingClientRect().right <= innerWidth + 1)), "넘치는 칸");
    // 이레가 지나면 오래됨 표시, 음성에서는 뺌
    const o = await open("law", undefined, "2027-01-06T03:00:00Z"); await o.waitForSelector(".lwc"); assert.ok((await o.textContent(".lwc")).includes("확인한 지 오래됨")); assert.ok(!(await o.evaluate(() => lawLines().join(" "))).includes("디지털자산기본법"));
    // 못 받으면 못 받았다고 적어요
    laws = null; const f = await open("law"); await f.waitForFunction(() => document.querySelector("#cry").textContent.includes("법안 풀이를 못 받았어요"), null, { timeout: 15000 });
    assert.deepEqual(errs, []);
  } finally { await browser.close(); server.close(); }
});
