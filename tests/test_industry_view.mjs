// 산업 흐름 화면 회귀 테스트(2026-12-27 사용자 요청): 전체 산업 명단, 내 산업 고르기, 단추를 눌러도 화면은 그대로 두고 아래만 바뀜.
//   node --test tests/test_industry_view.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";

let chromium = null;
try { ({ chromium } = createRequire(import.meta.url)("playwright")); } catch { /* 브라우저가 없는 곳에서는 건너뛰어요 */ }
const doc = JSON.parse(readFileSync(new URL("../docs/industry_ai.json", import.meta.url)));
const NOW = "2026-12-28T03:00:00Z", none = doc.catalog.find((c) => !doc.items[c.id]);
const sec = (name) => ({ name, n24: 10, share: 5, change: 1, spark: [1, 2, 3], press: 2, tele: 1, inst: 0, insts: [], headlines: [] });
const tab = { date: "2026-12-28", time: "20:50", title: "시험 브리핑", summary: "긴 요약이에요. ".repeat(60), mood: "중립", periods: [], watch: [], early: [], risks: [], changes: "" };
const DATA = {
  "/news.json": { updated: NOW, sources: [], items: [] },
  "/insights.json": { updated: NOW, cats: {}, industry: { days: ["2026-12-26", "2026-12-27", "2026-12-28"], sectors: ["반도체", "조선·해운", "방산"].map(sec), inst: [], inst_heads: [], inst_total: 0 } },
  "/briefing.json": { updated: NOW, tabs: { industry: tab } },
};

test("산업 명단과 아래 칸", { skip: chromium ? false : "playwright 없음", timeout: 60000 }, async () => {
  const types = { html: "text/html", js: "text/javascript", json: "application/json" }, puts = [];
  const server = createServer((req, res) => {
    const path = req.url.split("?")[0], json = (x) => { res.setHeader("content-type", "application/json; charset=utf-8"); res.end(JSON.stringify(x)); };
    if (path === "/api/me") return json({ id: "tester", admin: false });
    if (path === "/api/watch") {
      if (req.method !== "PUT") return json({ list: ["coin:KRW-BTC", "ind:!", "ind:조선", "ind:수소"] });
      let b = ""; req.on("data", (c) => { b += c; }); return req.on("end", () => { puts.push(JSON.parse(b).list); json({ ok: true }); });
    }
    try {
      const body = DATA[path] ? JSON.stringify(DATA[path]) : readFileSync(new URL(`../docs${path}`, import.meta.url));
      res.setHeader("content-type", `${types[path.split(".").pop()] || "text/plain"}; charset=utf-8`); res.end(body);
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
      const click = (q) => p.evaluate((q) => document.querySelector(q).click(), q), cards = () => p.$$eval("#ind [data-indk]", (L) => L.map((b) => b.dataset.indk));
      await p.waitForFunction(() => document.querySelector('#filters [data-c="industry"]') && /KRW-BTC"\]$/.test(localStorage.getItem("watch2") || ""));
      await click('#filters [data-c="industry"]');
      // 계정에 담아 둔 내 산업만 먼저 보이고, 'ind:' 줄은 관심종목에 섞이지 않아요
      await p.waitForFunction(() => document.querySelectorAll("#ind [data-indk]").length === 2);
      assert.deepEqual((await cards()).sort(), ["수소", "조선"]);
      assert.equal(await p.evaluate(() => localStorage.getItem("watch2")), '["coin:KRW-BTC"]');
      // 뉴스로 본 흐름: 산업 카드와 누른 단추는 제자리, 내용은 단추 아래. 다시 산업 진단으로 돌아와도 제자리
      const top = (q) => p.evaluate((q) => document.querySelector(q).getBoundingClientRect().top, q), wait = () => p.waitForTimeout(700);
      await p.evaluate(() => document.querySelector(".idbar").scrollIntoView({ block: "center" })); await p.waitForTimeout(150);
      for (const v of ["news", "diag", "news"]) {
        const y = await top(`[data-indv="${v}"]`); await click(`[data-indv="${v}"]`); await wait();
        assert.ok(Math.abs(await top(`[data-indv="${v}"]`) - y) <= 3, `${v}: 단추가 움직였어요`);
        assert.equal((await cards()).length, 2);
        assert.equal(await p.evaluate(() => !!document.querySelector("#idpane .idans")), v === "diag");
      }
      assert.ok(await p.evaluate(() => { const b = document.querySelector("#brief"); return b.closest("#idpane") && !b.hidden && /시험 브리핑/.test(b.textContent); }), "흐름 브리핑은 아래 칸 안에");
      assert.ok(await top("#idpane") > await top(".idbar"));
      // 전체: 명단이 모두 보이고, 조사 전 산업은 판정을 지어내지 않아요
      await click('[data-indg="all"]'); await wait(); assert.equal((await cards()).length, doc.catalog.length);
      if (none) {
        await click(`[data-indk="${none.id}"]`); await wait();
        assert.match(await p.textContent("#idpane .idans"), /조사 전.*아직 조사하지 않은 산업/s); assert.equal(await p.evaluate(() => !!document.querySelector("#idpane .idc")), false);
      }
      // 뉴스를 보다가 산업을 누르면 진단으로, 내용은 화면 안에
      await click('[data-indv="news"]'); await click('[data-indk="조선"]'); await p.waitForTimeout(1200);
      assert.match(await p.textContent("#idpane .idans"), /조선/); assert.ok(await top("#idpane .idans") < viewport.height * 0.75);
      // ★ 담기·빼기는 계정에 저장
      await click('[data-indst="반도체"]'); await click('[data-indg="mine"]'); assert.deepEqual((await cards()).sort(), ["반도체", "수소", "조선"]);
      await click('[data-indst="수소"]'); assert.deepEqual((await cards()).sort(), ["반도체", "조선"]);
      await p.waitForTimeout(1400); const last = puts.at(-1); assert.ok(last.includes("ind:반도체") && !last.includes("ind:수소") && last.includes("coin:KRW-BTC"));
      // 다른 화면에 가면 흐름 브리핑 카드는 제자리로 돌아가요
      await click('[data-indv="news"]'); await click('#filters [data-c="insight"]'); await p.waitForTimeout(200);
      assert.ok(await p.evaluate(() => document.querySelector("#brief").nextElementSibling === document.querySelector("#ins")));
      assert.ok(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)); assert.deepEqual(errors, []);
      await p.close();
    }));
  } finally { await browser.close(); server.close(); }
});
