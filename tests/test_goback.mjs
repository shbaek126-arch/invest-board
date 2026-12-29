// 보던 자리로 돌아가기·이동 위치 표시 회귀 테스트(2026-12-27 사용자 요청).   node --test tests/test_goback.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";

let chromium = null;
try { ({ chromium } = createRequire(import.meta.url)("playwright")); } catch { /* 브라우저가 없는 곳에서는 건너뛰어요 */ }

const code = (i) => String(100000 + i);
const LIST = Array.from({ length: 60 }, (_, i) => ({ mk: "kr", code: code(i), name: "시험회사" + i, tags: ["시총"], notes: [], dart: "https://dart.fss.or.kr/x?" + i, sum: {} }));
const OWN = { updated: "2026-12-23T10:00:00+09:00", items: LIST };
const art = (n, url) => ({ id: "rss:" + n, time: "2026-12-23T11:00:00Z", title: "시험 기사 " + n, summary: "", source: "시험신문", url, market: "경제" });
const DATA = {
  "/news.json": { updated: "2026-12-23T12:30:00Z", sources: [], items: [art(1, "https://a.example/1"), art(2, "https://news.google.com/rss/2")] },
  "/topic_news.json": { items: [] }, "/config.json": { relay: "" }, "/ownership.json": OWN, "/profile.json": OWN, "/profile_ai.json": { items: {} },
};

test("보던 자리로 돌아오고, 가는 곳이 보여요", { skip: chromium ? false : "playwright 없음", timeout: 90000 }, async (t) => {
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
    for (const [name, viewport] of [["PC", { width: 1600, height: 900 }], ["휴대폰", { width: 390, height: 844 }]]) await t.test(name, async () => {
      const p = await browser.newPage({ viewport }), errors = [];
      p.on("pageerror", (e) => errors.push(e.message));
      await p.route(/^https?:\/\/(?!localhost)/, (r) => r.abort());
      await p.addInitScript(() => { localStorage.setItem("ptag", '"전체"'); localStorage.setItem("otag", '"전체"'); }); p.setDefaultTimeout(8000);
      await p.goto(base + "/index.html"); await p.waitForSelector("#filters [data-c]", { state: "attached" });
      const click = (q) => p.evaluate((q) => document.querySelector(q).click(), q);
      const top = (q) => p.evaluate((q) => { const e = document.querySelector(q); return e && e.offsetParent ? Math.round(e.getBoundingClientRect().top) : null; }, q);
      const near = async (q, want, why) => { await p.waitForFunction(([q, w]) => { const e = document.querySelector(q); return e && e.offsetParent && Math.abs(e.getBoundingClientRect().top - w) < 4; }, [q, want], { timeout: 6000 }).catch(async () => assert.fail(`${why}: ${await top(q)} (원래 ${want})`)); };
      const title = (rx) => p.waitForFunction((s) => new RegExp(s).test(document.querySelector("#nttl").textContent), rx, { timeout: 5000 });
      const bar = () => p.evaluate(() => { const b = document.querySelector("#bkbar"); return b.hidden ? "" : b.textContent; });
      const after = (q) => p.evaluate((q) => getComputedStyle(document.querySelector(q), "::after").content, q);

      // 가는 곳 표시: 기사는 '기사', DART 는 이미 글에 있으면 화살표만, 보드 안은 '세부사항'
      await click('#filters [data-c="every"]'); await p.waitForSelector("#news td.h a[data-to]");
      assert.deepEqual(await p.$$eval("#news td.h>a", (L) => L.map((a) => a.dataset.to)), ["기사", "기사"]);

      // 같은 화면: 목록 가운데 회사 → 아래 세부사항 → 목록의 그 줄로
      await click('#filters [data-c="profile"]'); const row = `#prf tr[data-psel="kr:${code(30)}"]`; await p.waitForSelector(row, { state: "attached" });
      assert.match(await after(row + ">td.nm"), /세부사항/);
      await p.waitForTimeout(400); await p.evaluate((q) => document.querySelector(q).scrollIntoView({ block: "center" }), row); await p.waitForTimeout(300);
      const inner = () => p.evaluate(() => Math.round(document.querySelector("#prf .otw").scrollTop)), in0 = await inner(); assert.ok(in0 > 0); const y0 = await top(row); await click(row + ">td.nm"); await p.waitForSelector("[data-bk]"); assert.match(await bar(), /← 보던 자리로/);
      await click("[data-bk]"); await near(row, y0, "목록으로 돌아오기"); assert.equal(await inner(), in0, "표 안에서 넘긴 자리"); assert.equal(await bar(), "");

      // 다른 화면: 회사 프로필 → 지분구조(고른 회사의 세부사항이 보임) → 단추·뒤로 가기로 돌아오기
      await click(row + ">td.nm"); await p.waitForSelector("[data-bk]"); await p.waitForTimeout(1500);
      const go = "#pdet [data-ogo]"; assert.match(await after(go), /세부사항/); assert.equal(await p.getAttribute("#pdet a[href*=dart]", "data-to"), "");
      const y1 = await top(go);
      await click(go); await title("지분구조"); await p.waitForFunction(() => { const e = document.querySelector("#odet"); return e && /시험회사30/.test(e.textContent) && e.getBoundingClientRect().top < innerHeight / 2; });
      assert.match(await bar(), /← 회사 프로필 보던 자리로/);
      const look = await p.evaluate(() => { const d = document.querySelector("#bkbar>div"), s = getComputedStyle(d); return [s.animationName, getComputedStyle(d.querySelector("[data-bk]")).color, s.borderColor]; });
      assert.deepEqual(look, ["bkglow", "rgb(201, 182, 255)", "rgb(201, 182, 255)"], "연보라로 은은하게 깜빡임");
      // 단추가 글을 가리지 않아요: PC 는 본문 칸 아래에 자기 줄, 휴대폰은 끝까지 내려도 마지막 글이 단추 줄 위에(2026-12-29 사용자 신고)
      const lap = await p.evaluate(async () => { const y0 = scrollY; if (innerWidth <= 1100) { scrollTo({ top: 1e7, behavior: "instant" }); await new Promise((ok) => setTimeout(ok, 100)); } const r = Math.round(document.querySelector("#newsgrid").getBoundingClientRect().bottom - document.querySelector("#bkbar").getBoundingClientRect().top); scrollTo({ top: y0, behavior: "instant" }); return r; });
      assert.ok(lap <= 1, `단추 줄이 본문을 ${lap}px 가려요`);
      await click("[data-bk]"); await title("회사 프로필"); await near(go, y1, "단추로 돌아오기"); await p.waitForTimeout(300);
      await click(go); await title("지분구조"); await p.waitForTimeout(300); await p.evaluate(() => history.back()); await title("회사 프로필"); await near(go, y1, "뒤로 가기");

      // 왼쪽 메뉴로 다시 들어가도 보던 자리, 같은 메뉴를 또 누르면 맨 위
      await click(go); await title("지분구조"); await p.waitForTimeout(300); await click('#filters [data-c="profile"]'); await near(go, y1, "메뉴로 돌아오기"); assert.match(await bar(), /맨 위로/);
      await p.waitForTimeout(300); await click('#filters [data-c="profile"]'); assert.equal(await p.evaluate(() => document.querySelector("#newsgrid").scrollTop), 0); assert.equal(await bar(), "");
      assert.deepEqual(errors, []); await p.close();
    });
  } finally { await browser.close(); server.close(); }
});
