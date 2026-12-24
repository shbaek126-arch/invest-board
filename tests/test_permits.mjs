// 허락받은 출처 화면.   node --test tests/test_permits.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";

let chromium = null;
try { ({ chromium } = createRequire(import.meta.url)("playwright")); } catch { /* 브라우저가 없는 곳에서는 건너뛰어요 */ }
const it = (o) => ({ name: "가나신문", kind: "언론사", sites: ["a.example"], scope: "제목·링크", how: "메일 답장", granted: "2026-12-20", ...o });

test("허락받은 출처 화면", { skip: chromium ? false : "playwright 없음", timeout: 60000 }, async () => {
  let items = [];
  const types = { html: "text/html", js: "text/javascript", json: "application/json" };
  const server = createServer((req, res) => {
    const path = req.url.split("?")[0];
    try {
      const body = path === "/permits.json" ? JSON.stringify({ updated: "2026-12-24", items }) : readFileSync(new URL("../docs" + path, import.meta.url));
      res.writeHead(200, { "content-type": types[path.split(".").pop()] || "text/plain" }); res.end(body);
    } catch { res.writeHead(404); res.end(); }
  });
  await new Promise((r) => server.listen(0, "127.0.0.1", r));
  const browser = await chromium.launch(), url = `http://127.0.0.1:${server.address().port}/index.html`;
  try {
    for (const viewport of [{ width: 1600, height: 900 }, { width: 390, height: 844 }]) {
      items = [];
      const p = await browser.newPage({ viewport }), errors = [], wide = viewport.width > 1100;
      p.on("pageerror", (e) => errors.push(e.message)); await p.route(/^https?:\/\/(?!127\.0\.0\.1)/, (r) => r.abort());
      const go = async (c) => { if (!wide) await p.click("#mbar"); await p.click(`#filters [data-c="${c}"]`); };
      const vis = (q) => p.evaluate((q) => !!document.querySelector(q).offsetParent, q);
      await p.goto(url); await p.waitForSelector('#filters [data-c="permit"]', { state: "attached" }); await go("permit");
      await p.waitForSelector("[data-pmt0]"); assert.match(await p.textContent("#nttl"), /^✅ 허락받은 출처$/);
      assert.deepEqual([await vis("#pmt"), await vis("#newsgrid"), await vis("#brf"), await vis("#gls")], [true, false, false, false]);
      items = [it({}), it({ name: "<b>다라", sites: ["b.example"], until: "2020-01-01" })];
      await p.reload(); await p.waitForSelector("#pmtt tbody tr");
      assert.equal(await p.locator("#pmtt tbody tr").count(), 2); assert.match(await p.textContent("#pmt h3"), /1곳/); assert.match(await p.textContent("#pmtt"), /<b>다라.*기한 지남/s);
      if (!wide) assert.equal(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
      if (process.env.SHOT) { await p.screenshot({ path: `${process.env.SHOT}-${viewport.width}.png` }); }
      await go("gls"); assert.deepEqual([await vis("#pmt"), await vis("#gls")], [false, true]);
      await go("permit"); await go("liq"); assert.deepEqual([await vis("#pmt"), await vis("#newsgrid"), await vis("#mon")], [false, true, true]);
      assert.deepEqual(errors, []); await p.close();
    }
  } finally { await browser.close(); server.close(); }
});
