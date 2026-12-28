// 펼치기·접기는 누를 때만: 마우스를 올리거나 자료가 새로 와도 다른 칸이 저절로 열리지 않는지(2026-12-28 사용자 신고).   node --test tests/test_fold_click.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";

let chromium = null;
try { ({ chromium } = createRequire(import.meta.url)("playwright")); } catch { /* 브라우저가 없는 곳에서는 건너뛰어요 */ }

test("마우스를 올릴 때 칸을 펼치는 코드나 모양이 없어요", () => {
  const files = ["index.html", "glossary.html", "glossary.js", "prose.js", "tips.js"].map((f) => readFileSync(new URL("../docs/" + f, import.meta.url), "utf8")).join("\n");
  assert.doesNotMatch(files, /details[^{};]*:hover[^{}]*\{[^}]*(display|height|visibility|content-visibility)\s*:/);
  assert.doesNotMatch(files, /(mouseenter|mouseover|pointerover|pointerenter)[^\n]{0,200}\.open\s*=\s*true/);
});

const at = "2026-12-26T12:00:00+09:00";
const chart = Array.from({ length: 60 }, (_, i) => [`2026-${i < 30 ? "10" : "11"}-${String(i % 30 + 1).padStart(2, "0")}`, 1 + i / 100, 1000]);
const tech = { read: { k: "trend", label: "동행", line: "판독 근거 글이에요.", event: [] }, brief: [{ title: "국면·위치", line: "한 줄이에요." }], steps: [], badges: { rsi: "RSI 41 보통", obv: "OBV 평균선 위", sample: { n: 5 } }, guides: { rsi: { what: "해석", look: "볼 것", stance: "방향" } }, risk: { line: "핵심 리스크예요." }, flags: [] };
const DATA = {
  "/news.json": { updated: at, sources: [], items: [] }, "/topic_news.json": { items: [] }, "/config.json": { relay: "" },
  "/watch.json": { updated: at, items: [{ id: "XRP", type: "coin", name: "XRP (리플)", status: "current", since: "2026-12-04", last: 1.5, chg: { "1d": 1 }, trend: { label: "상승 쪽 기울기", ma: {}, tech }, signals: [], disc: [], moves: [], chart, cfg: { id: "XRP", type: "coin", name: "XRP (리플)" } }] },
};

test("화면", { skip: chromium ? false : "playwright 없음", timeout: 90000 }, async (t) => {
  const types = { html: "text/html", js: "text/javascript", json: "application/json" };
  const server = createServer((req, res) => {
    const path = decodeURIComponent(req.url.split("?")[0]);
    try { const body = DATA[path] ? JSON.stringify(DATA[path]) : readFileSync(new URL(`../docs${path}`, import.meta.url)); res.setHeader("content-type", `${types[path.split(".").pop()] || "text/plain"}; charset=utf-8`); res.end(body); }
    catch { res.statusCode = 404; res.end(); }
  });
  await new Promise((ok) => server.listen(0, "localhost", ok));
  const browser = await chromium.launch(), errors = [];
  const open = async (cat) => {
    const p = await browser.newPage({ viewport: { width: 1700, height: 950 } }); p.setDefaultTimeout(8000); p.on("pageerror", (e) => errors.push(e.message));
    await p.route(/^https?:\/\/(?!localhost)/, (r) => r.abort());
    await p.goto(`http://localhost:${server.address().port}/index.html`); await p.waitForSelector("#filters [data-c]", { state: "attached" });
    await p.evaluate((c) => document.querySelector(`#filters [data-c="${c}"]`).click(), cat);
    return p;
  };
  const REST = 1700;   // 누른 직후(1.5초)가 지나야 자동 갱신과 같은 처지가 돼요
  try {
    await Promise.all([t.test("제목이 같은 칸이 여럿이어도 누른 칸만 바뀌어요", async () => {
      const p = await open("xrp"), S = p.locator("#newsgrid details>summary", { hasText: /^근거 더 보기$/ });
      await S.nth(1).waitFor(); const n = await S.count(); assert.ok(n >= 2, `같은 제목 칸 ${n}개`);
      const st = () => S.evaluateAll((L) => L.map((s) => s.parentElement.open));
      const only = (...k) => Array.from({ length: n }, (_, i) => k.includes(i));
      const hover = async () => {
        await p.waitForTimeout(REST); const plot = p.locator("#newsgrid .wtc .wplot").first(); await plot.scrollIntoViewIfNeeded(); await p.waitForTimeout(600);
        const r = await plot.boundingBox(); for (const f of [0.3, 0.4, 0.5]) await p.mouse.move(r.x + r.width * f, r.y + r.height / 2);
        assert.ok(await plot.locator(".wcur").isVisible(), "그래프 값 상자는 그대로 떠요");
        for (let i = 0; i < n; i++) await S.nth(i).hover();
        await p.waitForTimeout(100);
      };
      assert.deepEqual(await st(), only()); await hover(); assert.deepEqual(await st(), only(), "올리기만 하면 안 열려요");
      await S.nth(0).click(); await hover(); assert.deepEqual(await st(), only(0), "누른 칸만 열려요");
      await S.nth(1).click(); await S.nth(0).click(); await hover(); assert.deepEqual(await st(), only(1), "접은 칸은 다시 열리지 않아요");
    }), t.test("자료가 새로 와서 다시 그려도 사람이 펼치고 접은 대로예요", async () => {
      const p = await open("gauge"); await p.waitForTimeout(600);
      const card = (n, o) => `<div class="kpis"><h4>${n}</h4><details${o ? " open" : ""}><summary>근거</summary><p>글</p></details></div>`;
      const draw = (h) => p.evaluate((h) => { let d = document.getElementById("smp"); if (!d) { d = document.createElement("div"); d.id = "smp"; document.getElementById("newsgrid").prepend(d); } d.innerHTML = h; }, h);
      const st = () => p.$$eval("#smp details", (L) => L.map((d) => d.open));
      await draw(card("가") + card("나") + card("다", true));
      const S = p.locator("#smp summary"); await S.nth(1).click(); await S.nth(2).click(); await p.waitForTimeout(REST);
      await draw(card("가") + card("나") + card("다", true)); await p.waitForTimeout(100);
      assert.deepEqual(await st(), [false, true, false]);
      await draw(card("새로 온 것") + card("가") + card("나") + card("다", true)); await p.waitForTimeout(100);
      assert.deepEqual(await st(), [false, false, true, false], "줄이 끼어들어도 옆 칸이 열리지 않아요");
    })]);
    assert.deepEqual(errors, []);
  } finally { await browser.close(); server.close(); }
});
