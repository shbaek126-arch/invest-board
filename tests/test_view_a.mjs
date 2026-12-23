// 임시 A안 화면(docs/a.html) 회귀 테스트. A·B 를 정하면 함께 지워요.   node --test tests/test_view_a.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";

let chromium = null;
try { ({ chromium } = createRequire(import.meta.url)("playwright")); } catch { /* 브라우저가 없는 곳에서는 건너뛰어요 */ }

test("A안 임시 화면", { skip: chromium ? false : "playwright 없음", timeout: 90000 }, async () => {
  const types = { html: "text/html", js: "text/javascript", json: "application/json" };
  const server = createServer((req, res) => {
    const path = req.url.split("?")[0];
    try { const b = readFileSync(new URL(`../docs${path === "/" ? "/index.html" : path}`, import.meta.url)); res.setHeader("content-type", `${types[path.split(".").pop()] || "text/html"}; charset=utf-8`); res.end(b); } catch { res.statusCode = 404; res.end(); }
  });
  await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
  const browser = await chromium.launch(), base = `http://127.0.0.1:${server.address().port}/`;
  try {
    for (const viewport of [{ width: 1920, height: 950 }, { width: 1366, height: 768 }, { width: 390, height: 844 }]) {
      const p = await browser.newPage({ viewport }), errors = [];
      p.on("pageerror", (e) => errors.push(e.message));
      await p.route(/^https?:\/\/(?!127\.0\.0\.1)/, (r) => r.abort());
      await p.goto(base + "a.html"); await p.waitForSelector(".avb"); await p.waitForFunction(() => document.querySelector("#filters [data-c]"));
      const vis = (q) => p.evaluate((q) => !!document.querySelector(q)?.offsetParent, q);
      if (viewport.width > 1100) {
        assert.deepEqual(await p.evaluate(() => [...document.querySelectorAll(".avt")].map((x) => x.dataset.avt)), ["거시·해석", "산업·수급", "종목·기업·검증", "디지털자산", "투자", "일반", "tg", "my"]);
        assert.equal(await vis('[data-c="liq"]'), false);
        for (const k of ["투자", "일반", "tg", "my", "디지털자산", "거시·해석"]) {
          await p.click(`[data-avt="${k}"]`);
          assert.equal(await p.evaluate(() => { const o = [...document.querySelectorAll(".avp:not([hidden])")], r = o[0].getBoundingClientRect(), x = r.left + r.width / 2, y = r.bottom - 8; return o.length === 1 && r.right <= innerWidth && o[0].contains(document.elementFromPoint(x, y)); }), true, k);
        }
        await p.keyboard.press("Escape"); assert.equal(await vis(".avp:not([hidden])"), false);
        await p.click('[data-avt="거시·해석"]'); await p.click('[data-c="liq"]');
        assert.equal(await vis(".avp:not([hidden])"), false);
        assert.match(await p.textContent('[data-avt="거시·해석"]'), /› 신용·유동성 모니터/); await p.waitForFunction(() => document.querySelector(".mon3")?.offsetParent);
        // 분야는 여러 개를 이어 고를 수 있게 펼친 채로 둬요
        await p.click('[data-avt="tg"]'); await p.click('.avp:not([hidden]) [data-topic]'); assert.equal(await vis(".avp:not([hidden])"), true);
        await p.mouse.click(viewport.width - 200, viewport.height - 60); assert.equal(await vis(".avp:not([hidden])"), false);
        const h = await p.evaluate(() => { const r = document.querySelector("#newsgrid").getBoundingClientRect(); return { h: Math.min(r.bottom, innerHeight) - r.top, side: document.documentElement.scrollWidth <= innerWidth + 1 }; });
        assert.ok(h.h > viewport.height * 0.55 && h.side, JSON.stringify(h));
        // 창을 좁혔다 넓혀도 메뉴가 살아 있어요
        await p.setViewportSize({ width: 1000, height: 900 }); assert.equal(await vis("#mbar"), true);
        await p.setViewportSize(viewport); await p.waitForTimeout(200); assert.equal(await vis('[data-avt="tg"]'), true);
      } else { await p.click("#mbar"); assert.equal(await vis('[data-c="liq"]'), true); await p.click('#filters [data-c="liq"]'); assert.equal(await vis("#filters"), false); }
      await p.click(".avb a"); await p.waitForFunction(() => document.querySelector("#side") && !document.querySelector(".avb"));
      assert.deepEqual(errors, []); await p.close();
    }
  } finally { await browser.close(); server.close(); }
});
