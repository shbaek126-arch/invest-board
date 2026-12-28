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
  let items = [], me = { id: "boss", admin: true }, notes = {}, asked = 0;
  const types = { html: "text/html", js: "text/javascript", json: "application/json" };
  const server = createServer((req, res) => {
    const path = req.url.split("?")[0], J = (o, s = 200) => { res.writeHead(s, { "content-type": "application/json" }); res.end(JSON.stringify(o)); };
    if (path === "/api/me") return J(me);
    if (path === "/permits.json" || path === "/api/permit-notes") { asked++; if (!me.admin) return J({ error: "x" }, 403); }
    if (path === "/api/permit-notes") {
      if (req.method !== "PUT") return J({ notes });
      let b = ""; req.on("data", (d) => { b += d; }); req.on("end", () => { const { site, ...o } = JSON.parse(b); notes[site] = o; J({ ok: true, notes }); }); return;
    }
    try {
      const body = path === "/permits.json" ? JSON.stringify({ updated: "2026-12-24", items }) : readFileSync(new URL("../docs" + path, import.meta.url));
      res.writeHead(200, { "content-type": types[path.split(".").pop()] || "text/plain" }); res.end(body);
    } catch { res.writeHead(404); res.end(); }
  });
  await new Promise((r) => server.listen(0, "127.0.0.1", r));
  const browser = await chromium.launch(), url = `http://127.0.0.1:${server.address().port}/index.html`;
  try {
    for (const viewport of [{ width: 1600, height: 900 }, { width: 390, height: 844 }]) {
      items = []; notes = {};
      const p = await browser.newPage({ viewport }), errors = [], wide = viewport.width > 1100; await p.addInitScript(() => localStorage.setItem("abseen", "1")); /* 첫 안내 팝업은 이미 본 것으로 */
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
      // 답장: 접어 둔 채로 있고, 누르면 펼쳐지고, 넣고 고칠 수 있어요. HTML 은 글자로만
      await p.click('[data-pme="a.example"]'); await p.fill("[data-pmt]", "안녕하세요.\n<i>써도</i> 돼요."); await p.evaluate(() => renderNews()); // 적는 동안 새 뉴스가 와도 그대로
      assert.match(await p.inputValue("[data-pmt]"), /써도/); await p.click("[data-pmsv]"); await p.waitForSelector('[data-pmd="a.example"][open]');
      assert.match(await p.textContent(".pmtx"), /<i>써도<\/i> 돼요/);
      if (process.env.SHOT) await p.screenshot({ path: `${process.env.SHOT}-open-${viewport.width}.png` });
      await p.click("#pmtt td summary"); assert.equal(await p.locator("#pmtt td details[open]").count(), 0); await p.reload(); await p.waitForSelector("#pmtt td summary"); assert.equal(await p.locator("#pmtt td details[open]").count(), 0);
      if (process.env.SHOT) { await p.screenshot({ path: `${process.env.SHOT}-${viewport.width}.png` }); }
      await go("gls"); assert.deepEqual([await vis("#pmt"), await vis("#gls")], [false, true]);
      await go("permit"); await go("liq"); assert.deepEqual([await vis("#pmt"), await vis("#newsgrid"), await vis("#mon")], [false, true, true]);
      // 거절한 곳: 빈칸이 있으면 저장하지 않고, 넣으면 허락받은 곳 수와 섞이지 않아요
      await go("permit"); await p.click('[data-pmk="no"]'); assert.deepEqual([await p.locator("#pmtt").count(), await p.locator("[data-pmn0]").count()], [0, 1]); await p.click('[data-pme="no:"]'); await p.fill('[data-pmf="name"]', "마바일보"); await p.fill('[data-pmf="site"]', "https://www.No.example/x"); await p.fill("[data-pmt]", "허용하지 않습니다.");
      await p.click("[data-pmno]"); assert.match(await p.textContent(".pmed"), /모두 적어/); assert.equal(await p.inputValue('[data-pmf="name"]'), "마바일보");
      await p.fill('[data-pmf="day"]', "2026-12-24"); await p.click("[data-pmno]"); await p.waitForSelector('#pmtn [data-pmd="no.example"][open]');
      assert.match(await p.textContent("#pmtn"), /마바일보.*2026년 12월 24일.*허용하지 않습니다/s); assert.deepEqual(await p.locator(".pmtab small").allTextContents(), ["1곳", "1곳"]); if (process.env.SHOT) await p.screenshot({ path: `${process.env.SHOT}-no-${viewport.width}.png` });
      await p.click('[data-pmk="ok"]'); assert.deepEqual([await p.locator("#pmtt tbody tr").count(), await p.locator("#pmtn").count()], [2, 0]);
      if (!wide) assert.equal(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
      // 관리자가 아니면 메뉴가 없고, 마지막에 보던 화면이 이곳이어도 열리지 않고, 자료를 부르지도 않아요
      await go("permit"); me = { id: "guest", admin: false }; asked = 0; await p.reload(); await p.waitForSelector('#filters [data-c="gls"]', { state: "attached" });
      assert.equal(await p.locator('#filters [data-c="permit"]').count(), 0); assert.deepEqual([await vis("#pmt"), await vis("#newsgrid"), asked], [false, true, 0]); assert.doesNotMatch(await p.textContent("#nttl"), /허락/);
      me = { id: "boss", admin: true };
      assert.deepEqual(errors, []); await p.close();
    }
  } finally { await browser.close(); server.close(); }
});
