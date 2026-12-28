// 새로고침 단추 하나로 합치기 회귀 테스트(2026-12-28 사용자 요청).   node --test tests/test_refresh.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";

let chromium = null;
try { ({ chromium } = createRequire(import.meta.url)("playwright")); } catch { /* 브라우저가 없는 곳에서는 건너뛰어요 */ }

const code = (i) => String(100000 + i);
const LIST = Array.from({ length: 60 }, (_, i) => ({ mk: "kr", code: code(i), name: "시험회사" + i, tags: ["시총"], notes: [], sum: {} }));
const OWN = { updated: "2026-12-23T10:00:00+09:00", items: LIST };
const word = (n) => Array.from({ length: 5 }, (_, k) => String.fromCharCode(0xac00 + (n * (977 + k * 613) + k * 331) % 11000, 0xac00 + (n * (1301 + k * 457)) % 11000, 0xac00 + (n * (709 + k * 211)) % 11000)).join(" ");
const news = (n0, n) => Array.from({ length: n }, (_, i) => ({ id: "rss:" + (n0 - i), time: new Date(Date.UTC(2026, 11, 23, 0, n0 - i)).toISOString(), title: word(n0 - i), summary: "", source: "시험신문", url: "https://a.example/" + (n0 - i), market: "경제" }));

test("새로고침 하나로 모두 새로 받고 보던 자리로 돌아와요", { skip: chromium ? false : "playwright 없음", timeout: 150000 }, async (t) => {
  const types = { html: "text/html", js: "text/javascript", json: "application/json" };
  const DATA = { "/topic_news.json": { items: [] }, "/config.json": { relay: "" }, "/ownership.json": OWN, "/profile.json": OWN, "/profile_ai.json": { items: {} }, "/api/watch": { list: null }, "/api/vpf": { ok: true, pos: {} } };
  let ver = 1, down = false, who = "kim";
  const server = createServer((req, res) => {
    const path = req.url.split("?")[0];
    if (down) { res.statusCode = 503; res.end("upstream"); return; }
    try {
      let body = path === "/api/me" ? JSON.stringify({ id: who, admin: true }) : path === "/news.json" ? JSON.stringify({ updated: new Date().toISOString(), sources: [], items: news(200 + ver * 3, 150) }) : DATA[path] ? JSON.stringify(DATA[path]) : readFileSync(new URL(`../docs${path}`, import.meta.url));
      if (path === "/index.html") body = String(body).replace("<title>", `<meta name="ver" content="${ver}"><title>`);
      res.setHeader("content-type", `${types[path.split(".").pop()] || (path.startsWith("/api/") ? "application/json" : "text/plain")}; charset=utf-8`); res.setHeader("cache-control", "no-cache"); res.end(body);
    } catch { res.statusCode = 404; res.end(); }
  });
  await new Promise((ok) => server.listen(0, "localhost", ok));
  const browser = await chromium.launch(), base = `http://localhost:${server.address().port}`;
  try {
    for (const [name, viewport] of [["PC", { width: 1600, height: 900 }], ["휴대폰", { width: 390, height: 844 }]]) await t.test(name, async () => {
      down = false; who = "kim"; ver = 1;
      const ctx = await browser.newContext({ viewport }), p = await ctx.newPage(), errors = []; p.on("pageerror", (e) => errors.push(e.message));
      await p.route(/^https?:\/\/(?!localhost)/, (r) => r.abort());
      await p.addInitScript(() => { for (const [k, v] of [["ptag", '"전체"'], ["otag", '"전체"'], ["abseen", "1"]]) localStorage.setItem(k, v); }); p.setDefaultTimeout(9000);
      const click = (q) => p.evaluate((q) => document.querySelector(q).click(), q);
      const top = (q) => p.evaluate((q) => { const e = document.querySelector(q); return e && e.offsetParent ? Math.round(e.getBoundingClientRect().top) : null; }, q);
      const near = (q, w, why) => p.waitForFunction(([q, w]) => { const e = document.querySelector(q); return e && e.offsetParent && Math.abs(e.getBoundingClientRect().top - w) < 4; }, [q, w]).catch(async () => assert.fail(`${why}: ${await top(q)} (원래 ${w})`));
      const done = () => p.waitForFunction(() => /^\d\d:\d\d 받음$/.test(document.querySelector("#rfat").textContent));
      const page = () => p.evaluate(() => document.querySelector("meta[name=ver]").content);
      const refresh = async () => { ver++; await p.evaluate(() => { window.__old = 1; }); await click("#rf"); await p.waitForFunction(() => !window.__old && document.querySelector("#rf")); await done(); assert.equal(await page(), String(ver), "바뀐 화면까지 새로 받음"); };
      await p.goto(base + "/index.html"); await done();
      assert.equal(await p.$$eval(".mast button", (L) => L.filter((b) => /새로고침/.test(b.textContent)).length), 1, "새로고침 단추는 하나");

      // 뉴스 목록 가운데: 새 기사가 위에 끼어도 읽던 기사가 같은 자리에
      await click('#filters [data-c="every"]'); await p.waitForSelector("#news td.h a"); const art = '#news a[href="https://a.example/150"]';
      await p.waitForSelector(art, { state: "attached" }); await p.evaluate((q) => document.querySelector(q).scrollIntoView({ block: "center" }), art); await p.waitForTimeout(400);
      const a0 = await top(art); await refresh(); await near(art, a0, "뉴스 읽던 자리");
      assert.ok(await p.$(`#news a[href="https://a.example/${200 + ver * 3}"]`), "새 기사도 받음");

      // 분석 화면: 고른 회사와 돌아가기 단추, 표 안에서 넘긴 자리까지
      await click('#filters [data-c="profile"]'); const row = `#prf tr[data-psel="kr:${code(30)}"]`; await p.waitForSelector(row, { state: "attached" }); await p.waitForTimeout(400);
      await p.evaluate((q) => document.querySelector(q).scrollIntoView({ block: "center" }), row); await p.waitForTimeout(300); const y0 = await top(row);
      await click(row + ">td.nm"); await p.waitForSelector("[data-bk]"); await p.waitForTimeout(1200);
      const go = "#pdet [data-ogo]", y1 = await top(go); await refresh(); await near(go, y1, "세부사항 보던 자리");
      assert.match(await p.textContent("#pdet"), /시험회사30/); await p.waitForTimeout(2200);
      await click("[data-bk]"); await near(row, y0, "새로고침 뒤에도 돌아가기 단추가 이어짐");

      // 저장하지 않은 입력이 있으면 먼저 물어요
      await p.evaluate(() => { const i = document.createElement("input"); i.id = "xin"; document.querySelector("#prf").prepend(i); i.value = "3"; window.__old = 1; });
      await click("#rf"); await p.waitForSelector("#rfmsg [data-rfgo]"); assert.ok(await p.evaluate(() => window.__old)); await click("#rfmsg div button:last-child"); await p.evaluate(() => document.querySelector("#xin").remove());

      // 못 받으면 보던 화면을 그대로 두고 알려요
      down = true; await click("#rf"); await p.waitForSelector("#rfmsg:not([hidden])"); assert.match(await p.textContent("#rfmsg"), /보던 화면을 그대로/); assert.ok(await p.evaluate(() => window.__old)); assert.equal(await p.textContent("#rfl"), "새로고침"); down = false;

      // 그사이 다른 아이디로 바뀌면 앞사람이 보던 것을 되돌리지 않아요
      await p.evaluate(() => { document.querySelector("#q").value = "앞사람검색"; }); who = "lee"; await refresh(); await p.waitForTimeout(500);
      assert.equal(await p.inputValue("#q"), ""); assert.equal(await p.evaluate(() => sessionStorage.getItem("rfsnap")), null);
      assert.deepEqual(errors, []); await ctx.close();
    });
  } finally { await browser.close(); server.close(); }
});
