// 코인 추적_1종 화면 회귀 테스트(2026-12-27).   node --test tests/test_cointrack.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";

let chromium = null;
try { ({ chromium } = createRequire(import.meta.url)("playwright")); } catch { /* 브라우저가 없는 곳에서는 건너뛰어요 */ }
const NOW = "2026-12-27T12:00:00Z", at = "2026-12-27T11:50:00+00:00";
const src = { as_of_timestamp: at, max_age_hours: 30, source_tier: "aggregator_api", source_url: "https://a.example/s" };
const T = (name, v, band) => ({ name, v, band, icon: "🌤️", ret: 1, parts: v == null ? [] : [["가격 자리", v, "설명"]], why: "365일 앞의 가격 기록이 아직 없어요" });
const item = (id, s, n, v, obs = []) => ({ id, s, n, mc: 5e9, r: 5, p: 2, src: "OKX", ...src, temp: { w: T("주간", 70, "따뜻함"), m: T("월간", 45, "미지근함"), y: T("연간", null) }, flow: "흐름 문장이에요.", health: { st: "ok", bad: 0, rows: [{ name: "하루 가격 기록", ok: true, at, note: "400일 치" }] }, obs, judge: { v, label: "", line: `${n} 자동 판정 문장이에요.`, good: ["좋은 까닭"], bad: ["나쁜 까닭"], flip: ["중단 검토로 바뀌는 때: 조건"] } });
const px = (p) => Array.from({ length: 400 }, (_, i) => [new Date(Date.parse("2026-12-27T00:00:00Z") - (399 - i) * 864e5).toISOString().slice(0, 10), p + i / 100, 1e6]);
const FILES = {
  "/coin_track.json": { updated: at, items: { bitcoin: item("bitcoin", "BTC", "비트코인", "keep"), ripple: item("ripple", "XRP", "XRP", "keep"), solana: item("solana", "SOL", "솔라나", "stop", [{ lv: "stop", k: "warn", t: "유의 종목으로 지정했어요", why: "까닭", resolved: true, ...src }]) }, log: {} },
  "/coin_track_ai.json": { items: { ripple: { id: "ripple", s: "XRP", n: "XRP", t: "2026-12-26T12:00:00+09:00", auto: "keep", v: "check", headline: "보이토스가 쓴 결론이에요.", why: [{ t: "까닭 하나", src: ["s1"] }, { t: "까닭 둘", src: ["s1"] }], obstacles: [{ t: "조사한 걸림돌", why: "설명", src: ["s1"] }], stop_if: ["멈출 조건"], sources: [{ id: "s1", title: "가", url: "https://a.example/1" }] } } },
  "/watch.json": { updated: at, items: [{ id: "XRP", type: "coin", name: "XRP (리플)", status: "current", since: "2026-12-04", chg: { "1d": 1 }, trend: { label: "상승 쪽 기울기" }, signals: [], disc: [], chart: [], cfg: { id: "XRP", type: "coin", name: "XRP (리플)" } }] },
  "/coin_px.json": { items: { solana: { src: "OKX", as_of_timestamp: at, rows: px(10) } } },
  "/crypto.json": { updated: at, coins: [{ id: "solana", s: "SOL", n: "Solana" }, { id: "dogecoin", s: "DOGE", n: "Dogecoin" }], kr: { names: { DOGE: "도지코인" } }, px: { rows: { BTC: px(100) } }, news: [{ id: "1", title: "솔라나 새 소식", url: "https://a.example/n", source: "시험", time: at, coin: ["SOL"], k: [] }], etf: {}, days: {} },
};

test("코인 추적_1종", { skip: chromium ? false : "playwright 없음", timeout: 90000 }, async () => {
  let api = null, posts = [], fail = false;   // api: null 이면 워커가 아직 /api/coins 를 모르는 상태
  const server = createServer((req, res) => {
    const path = req.url.split("?")[0], js = (o, c = 200) => { res.statusCode = c; res.setHeader("content-type", "application/json; charset=utf-8"); res.end(JSON.stringify(o)); };
    if (path === "/api/me") return js({ id: "tester", admin: false });
    if (path === "/api/track") return js({ start: "2026-12-04", current: [{ id: "XRP", type: "coin", name: "XRP (리플)", since: "2026-12-04" }], past: [] });
    if (path === "/api/coins" && api) {
      if (req.method === "GET") return js(api);
      let b = ""; req.on("data", (d) => { b += d; }); req.on("end", () => { if (fail) return js({ error: "x" }, 500); const o = JSON.parse(b); posts.push(o); api = { ...api, ...(o.cmp ? { cmp: o.cmp } : { one: o.one }) }; js({ ok: true, ...(o.cmp ? { cmp: o.cmp, dispatched: true } : { one: o.one }) }); }); return;
    }
    if (path.startsWith("/api/")) return js({}, 404);
    try {
      const body = FILES[path] ? JSON.stringify(FILES[path]) : readFileSync(new URL(`../docs${path}`, import.meta.url));
      res.setHeader("content-type", `${{ html: "text/html", js: "text/javascript", json: "application/json" }[path.split(".").pop()] || "text/plain"}; charset=utf-8`); res.end(body);
    } catch { res.statusCode = 404; res.end(); }
  });
  await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
  const browser = await chromium.launch(), url = `http://127.0.0.1:${server.address().port}/index.html`;
  try {
    for (const viewport of [{ width: 1600, height: 950 }, { width: 390, height: 844 }]) {
      api = null; posts = []; fail = false; delete FILES["/coin_index.json"];
      const p = await browser.newPage({ viewport }), errors = []; await p.addInitScript(() => localStorage.setItem("abseen", "1")); /* 첫 안내 팝업은 이미 본 것으로 */
      await p.clock.install({ time: new Date(NOW) }); p.on("pageerror", (e) => errors.push(e.message));
      await p.route(/^https?:\/\/(?!127\.0\.0\.1)/, (r) => r.abort());
      const text = (q) => p.evaluate((q) => document.querySelector(q)?.textContent || "", q), click = (q) => p.evaluate((q) => document.querySelector(q).click(), q);
      const has = (q, rx) => p.waitForFunction(([q, s]) => new RegExp(s, "s").test(document.querySelector(q)?.textContent || ""), [q, rx.source], { timeout: 6000 }).catch(async () => assert.fail(`${q}: ${rx} 없음 · ${(await text(q)).slice(0, 600)}`));
      const open = async () => { await p.goto(url); await p.waitForSelector('#filters [data-c="xrp"]', { state: "attached" }); await click('#filters [data-c="xrp"]'); };
      await open();
      assert.match(await text('#filters [data-c="xrp"]'), /코인 추적_1종/);
      // 처음에는 XRP, 감시 목록에 넣은 날부터 셈
      await has("#cnv", /오래 추적하며.*XRP 코인 추적 중.*추적 24일째.*보이토스가 쓴 결론.*주간.*70.*기록 부족.*조사한 걸림돌.*추적 상황.*다른 코인과 견주기/);
      assert.match(await text(".c1vd"), /계속하되 점검/);
      assert.equal(await p.evaluate(() => { const a = document.querySelector("#cyc").getBoundingClientRect(), b = document.querySelector("#cnv").getBoundingClientRect(); return a.bottom <= b.top; }), true);
      // 다른 화면으로 옮기면 코인 추적 내용은 남지 않아요(2026-12-28 사용자 신고: 종목 감시 위에 그대로 보임)
      for (const c of ["track", "own", "gauge", "all"]) {
        await click(`#filters [data-c="${c}"]`); assert.equal(await p.locator("#cnv").isVisible(), false, `${c} 화면에 코인 추적이 남음`);
        if (c === "track") { await has("#wtabout", /내 감시 종목 1개를 모두 함께 지켜보는 곳.*코인 1개예요.*상승 쪽 1개/); assert.doesNotMatch(await text("#trk"), /XRP를 고르면/); }
        assert.deepEqual(await p.evaluate(() => [...document.querySelectorAll("#newsgrid>[hidden]")].filter((e) => getComputedStyle(e).display !== "none").map((e) => e.id)), [], `${c}: 숨긴 칸이 보임`);
      }
      await click('#filters [data-c="xrp"]'); await has("#cnv", /다른 코인과 견주기/);
      // 검색: 없는 것은 없다고, 3분마다 다시 그려도 글자가 남아요
      // 빈 칸을 누른 직후 자료가 도착해 화면이 다시 그려져도 커서가 남아 첫 글자부터 들어가요
      await p.focus("#c1q"); await p.evaluate(() => renderNews()); assert.equal(await p.evaluate(() => document.activeElement.id), "c1q"); await p.keyboard.type("SOL"); await has("#c1res", /솔라나/);
      await p.fill("#c1q", "ㅋㅋㅋ"); await has("#c1res", /못 찾았어요/);
      await p.fill("#c1q", "도지"); await has("#c1res", /도지코인/); await p.evaluate(() => renderNews()); assert.equal(await p.inputValue("#c1q"), "도지"); await has("#c1res", /도지코인/);
      // 견주기 표: XLM 은 처음부터 있고, 걸림돌은 표와 아래 세부사항에 내용까지, 체크로 켜고 끄고, 검색해서 넣고 빼요
      await p.fill("#c1q", ""); const row = (id) => p.evaluate((id) => document.querySelector(`[data-c1con="${id}"]`)?.closest("tr").textContent || "", id);
      assert.match(await row("stellar"), /스텔라루멘✕XLM.*자료 기다리는 중/); assert.match(await row("solana"), /중단 검토.*1개.*유의 종목으로 지정했어요/); assert.match(await text(".c1cmp"), /걸림돌 수 세부사항.*솔라나 심각 1.*까닭/s);
      assert.equal(await p.evaluate(() => document.querySelector('[data-c1con="ripple"]').disabled), true, "메인 코인은 끌 수 없어요");
      // 메인 코인 1종과 견주는 코인을 나눠 보여요(2026-12-28 사용자 요청): 동그란 단추는 늘 하나만 켜져 있어요
      assert.match(await text(".c1h"), /⭐ 메인 코인.*XRP 코인 추적 중.*지금은 XRP.*견주는 코인/s); assert.match(await row("ripple"), /⭐ 메인/); assert.match(await row("stellar"), /메인으로/);
      const mains = () => p.evaluate(() => [...document.querySelectorAll("[data-c1main]:checked")].map((e) => JSON.parse(e.dataset.c1main).id)); assert.deepEqual(await mains(), ["ripple"]);
      await click('[data-c1main*="stellar"]'); await has(".c1cmp .c1cf", /XRP에서 스텔라루멘으로 바꿀까요/); await click("[data-c1no]"); assert.deepEqual(await mains(), ["ripple"]); assert.equal(await p.$(".c1cf"), null);
      await click('[data-c1con="solana"]'); await has(".c1cmp", /솔라나 추적을 멈췄어요/); assert.match(await row("solana"), /추적 안 함/); assert.doesNotMatch(await text(".c1cmp"), /솔라나 심각 1/);
      await p.evaluate(() => renderNews()); assert.match(await row("solana"), /추적 안 함/);
      await click('[data-c1cdel="solana"]'); await has(".c1cmp", /솔라나를 표에서 뺐어요.*다시 넣기/); assert.equal(await row("solana"), "");
      // 되돌리면 있던 자리와 체크까지 그대로. 체크를 끄지 않아도 ✕ 로 바로 빠지고, 메인 코인에는 ✕ 가 없어요(2026-12-28 사용자 요청)
      const order = () => p.evaluate(() => [...document.querySelectorAll("[data-c1con]")].map((e) => e.dataset.c1con)); await click("[data-c1cundo]"); await has(".c1cmp", /솔라나를 표에 다시 넣었어요/); assert.deepEqual(await order(), ["ripple", "bitcoin", "ethereum", "solana", "stellar"]); assert.match(await row("solana"), /추적 안 함/); assert.equal(await p.$("[data-c1cundo]"), null);
      await click('[data-c1con="solana"]'); await has(".c1cmp", /추적을 다시 시작/); assert.equal(await p.$('[data-c1cdel="ripple"]'), null); await click('[data-c1cdel="solana"]'); await has(".c1cmp", /솔라나를 표에서 뺐어요/); assert.equal(await row("solana"), "");
      await p.fill("#c1cq", "솔라나"); await has("#c1cres", /솔라나.*표에 넣고 추적하기/); await click("[data-c1cadd]"); assert.match(await row("solana"), /중단 검토/);
      await p.fill("#c1cq", "XRP"); await p.fill("#c1cq", ""); assert.equal(await p.evaluate(() => JSON.parse(localStorage.getItem("c1cmp")).at(-1).id), "solana", "워커가 모르면 이 기기에만");
      // 바꾸기 전에 한 번 묻고, 그만두면 그대로
      await p.fill("#c1q", "솔라나"); await has("#c1res", /솔라나/); await click("[data-c1pick]"); await has(".c1cf", /메인 코인을 XRP에서 솔라나로 바꿀까요.*오늘이 1일째.*XRP 추적은 24일째에서 끝/);
      await click("[data-c1no]"); await has("#cnv", /XRP 코인 추적 중/); assert.equal(await p.$(".c1cf"), null);
      await p.fill("#c1q", "SOL"); await has("#c1res", /솔라나/); await click("[data-c1pick]"); await click("[data-c1ok]");
      await has("#cnv", /솔라나 \(SOL\) 코인 추적 중.*추적 1일째.*메인 코인을 XRP에서 솔라나로 바꿨어요.*XRP는 견주기 표에 남아.*이 기기에만 저장.*지난 메인 코인 1개.*XRP.*중단 검토.*솔라나 자동 판정 문장.*나쁜 까닭/);
      assert.deepEqual(await mains(), ["solana"]); assert.match(await row("solana"), /⭐ 메인/); assert.match(await row("ripple"), /메인으로/);
      await has("#xrpv", /솔라나 자세히 보기.*가격 흐름.*솔라나 새 소식.*XRP만 모으고/); assert.equal(await p.locator("#brief").isVisible(), false);
      const say = await p.evaluate(() => speakLines().join(" ")); assert.match(say, /지금 추적하는 메인 코인은 솔라나예요.*중단 검토.*유의 종목/); assert.doesNotMatch(say, /PENDING|XRP의/);
      assert.equal(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), true);
      // 워커가 생기면 이 기기에 둔 코인을 옮기고, 저장이 안 되면 그대로 둬요
      api = { one: null, fav: [], past: [], cmp: null }; await open(); await has("#cnv", /솔라나 \(SOL\) 코인 추적 중/);
      await p.waitForFunction(() => localStorage.getItem("cone") === "null"); await p.waitForFunction(() => localStorage.getItem("c1cmp") === "null"); assert.equal(posts.find((x) => x.cmp).cmp.at(-1).id, "solana"); assert.deepEqual(posts.find((x) => x.one).one, { id: "solana", s: "SOL", n: "솔라나", since: "2026-12-27" });
      assert.doesNotMatch(await text("#cnv"), /이 기기에만/);
      // 전체 목록(coin_index.json)을 받으면 상위 30개 밖의 코인도 찾아요
      FILES["/coin_index.json"] = { rows: [["bitcoin", "BTC", "Bitcoin", "비트코인", 1], ["solana", "SOL", "Solana", "솔라나", 7], ["dogecoin", "DOGE", "Dogecoin", "도지코인", 9], ["far-coin", "FAR", "Far Coin", "먼코인", 700]] };
      await p.fill("#c1q", "먼코인"); await has("#c1res", /먼코인.*700위/);
      fail = true; await p.fill("#c1q", "비트"); await has("#c1res", /비트코인/); await click("[data-c1pick]"); await click("[data-c1ok]"); await has("#cnv", /솔라나 \(SOL\) 코인 추적 중.*저장하지 못했어요\. x\./);
      // 아직 자료가 없는 코인
      fail = false; await p.fill("#c1q", "DOGE"); await has("#c1res", /도지코인/); await click("[data-c1pick]"); await click("[data-c1ok]"); await has("#cnv", /도지코인 \(DOGE\) 코인 추적 중.*첫 수집이 끝나면.*다른 코인과 견주기/); assert.deepEqual(await mains(), ["dogecoin"]); assert.match(await row("solana"), /메인으로/);
      // 표에 없던 메인 코인도 내려오면 견주기 표에 남아요
      await click('[data-c1main*="ripple"]'); await click("[data-c1ok]"); await has("#cnv", /XRP 코인 추적 중.*도지코인에서 XRP로 바꿨어요.*도지코인은 견주기 표에 남아/); assert.equal(posts.filter((x) => x.cmp).at(-1).cmp.at(-1).id, "dogecoin"); assert.match(await row("dogecoin"), /메인으로/);
      assert.deepEqual(errors, []); await p.close();
    }
  } finally { await browser.close(); server.close(); }
});
