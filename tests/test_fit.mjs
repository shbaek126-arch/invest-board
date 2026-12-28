// 잘림 회귀 테스트: 글이 '…'로 잘리거나 표가 칸 밖으로 밀리지 않는지, 어쩔 수 없이 미는 표에는 안내가 있는지.   node --test tests/test_fit.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";

let chromium = null;
try { ({ chromium } = createRequire(import.meta.url)("playwright")); } catch { /* 브라우저가 없는 곳에서는 건너뛰어요 */ }

test("잘린 화면 없음", { skip: chromium ? false : "playwright 없음", timeout: 180000 }, async () => {
  const types = { html: "text/html", js: "text/javascript", json: "application/json" };
  const file = (p) => readFileSync(new URL(`../docs${p}`, import.meta.url));
  const server = createServer((req, res) => {
    const path = decodeURIComponent(req.url.split("?")[0]);
    try {
      const body = path === "/api/me" ? '{"id":"t","admin":true}' : path === "/api/track" ? file("/watch_list.json") : path === "/api/vpf" ? '{"ok":true,"pos":{}}' : file(path);
      res.setHeader("content-type", `${path.startsWith("/api/") ? "application/json" : types[path.split(".").pop()] || "text/plain"}; charset=utf-8`); res.end(body);
    } catch { res.statusCode = 404; res.end(); }
  });
  await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
  const browser = await chromium.launch();
  const scan = () => {
    const bad = [], name = (e) => `${e.tagName}.${typeof e.className === "string" ? e.className : ""}`, big = ".ptsc,.cowrap,.hgscroll,.vpwrap,.tblw";
    for (const e of document.querySelectorAll("#newsgrid, #newsgrid *, #today *")) {
      if (e.offsetParent === null || e.closest("svg")) continue;
      const c = getComputedStyle(e), ox = e.scrollWidth - e.clientWidth, t = (e.innerText || "").trim().slice(0, 30);
      if (e.clientWidth > 4 && ox > 2 && /hidden|clip/.test(c.overflowX)) bad.push(`글이 잘림 ${name(e)} ${ox}px "${t}"`);
      if (e.clientWidth > 4 && ox > 2 && /auto|scroll/.test(c.overflowX)) {
        if (!e.matches(big)) bad.push(`옆으로 밀림 ${name(e)} ${ox}px "${t}"`);
        else if (!e.classList.contains("slx")) bad.push(`밀 수 있다는 안내 없음 ${name(e)} ${ox}px`);
      }
    }
    return bad;
  };
  try {
    const run = async (width, tabs, extra) => {
      const p = await browser.newPage({ viewport: { width, height: 900 } });
      const errors = []; p.on("pageerror", (e) => errors.push(e.message));
      await p.route(/^https?:\/\/(?!localhost)/, (r) => r.abort());
      await p.goto(`http://localhost:${server.address().port}/index.html`);
      await p.waitForSelector('[data-c="own"]', { state: "attached" }); await p.waitForSelector("#today .tkr.wt b:not(:empty)", { state: "attached" }); await p.waitForTimeout(500);
      const bad = [];
      for (const c of tabs) {
        await p.evaluate((c) => document.querySelector(`[data-c="${c}"]`).click(), c); 
        let r = []; for (let i = 0; i < 12; i++) { await p.waitForTimeout(400); r = await p.evaluate(scan); if (i && !r.length) break; } // 느린 컴퓨터에서는 표를 다시 짜는 데 시간이 걸려요
        bad.push(...r.map((b) => `${width} ${c}: ${b}`));
      }
      if (extra) await extra(p);
      assert.deepEqual(errors, []); await p.close();
      return bad;
    };
    const tabs = ["own", "profile", "theme", "insight", "discover", "trade", "crypto", "advisor", "track"];
    const bad = await Promise.all([
      run(1600, tabs), run(1366, tabs, async (p) => {
        // 본문 칸이 좁아지면 카드로 풀리고, 넓어지면 표로 돌아와요
        await p.evaluate(() => document.querySelector('[data-c="own"]').click()); await p.waitForTimeout(500);
        const st = () => p.evaluate(() => { const t = document.querySelector(".own .otw>table"); return { card: t.classList.contains("fcard"), l: t.tBodies[0].rows[0].cells[1].dataset.l || "" }; });
        assert.equal((await st()).card, false);
        await p.setViewportSize({ width: 1110, height: 900 }); await p.waitForTimeout(500);
        assert.deepEqual(await st(), { card: true, l: "최대주주 쪽" });
        await p.setViewportSize({ width: 1366, height: 900 }); await p.waitForTimeout(500);
        assert.equal((await st()).card, false);
      }), run(1150, tabs), run(390, tabs),
    ]);
    assert.deepEqual(bad.flat(), []);
  } finally { await browser.close(); server.close(); }
});

test("긴 아이디여도 머리글이 화면 밖으로 넘치지 않음", { skip: chromium ? false : "playwright 없음", timeout: 60000 }, async () => {
  const types = { html: "text/html", js: "text/javascript", json: "application/json" };
  const server = createServer((req, res) => {
    const path = req.url.split("?")[0];
    try { const body = path === "/api/me" ? JSON.stringify({ id: "abcdefghijklmnopqrst", admin: true }) : readFileSync(new URL(`../docs${path}`, import.meta.url)); res.setHeader("content-type", `${path === "/api/me" ? types.json : types[path.split(".").pop()] || "text/plain"}; charset=utf-8`); res.end(body); }
    catch { res.statusCode = 404; res.end(); }
  });
  await new Promise((ok) => server.listen(0, "localhost", ok));
  const browser = await chromium.launch();
  try {
    const p = await browser.newPage({ viewport: { width: 1600, height: 900 } });
    await p.addInitScript(() => localStorage.setItem("abseen", "1")); await p.route(/^https?:\/\/(?!localhost)/, (r) => r.abort());
    await p.goto(`http://localhost:${server.address().port}/index.html`); await p.waitForSelector("#acct .aid"); await p.waitForTimeout(500);
    for (const width of [1341, 1440, 1600, 1601, 1700, 1920]) {
      await p.setViewportSize({ width, height: 900 }); await p.waitForTimeout(120);
      // 시각에 따라 길이가 달라지니 가장 긴 글로 맞춰요
      const over = await p.evaluate(async () => { document.querySelector(".sess .ny2 b").textContent = "미국 개장까지 10시간 59분!"; await new Promise((ok) => setTimeout(ok, 60)); return document.documentElement.scrollWidth - innerWidth; });
      assert.ok(over <= 1, `${width}px 에서 ${over}px 넘침`);
    }
  } finally { await browser.close(); server.close(); }
});
