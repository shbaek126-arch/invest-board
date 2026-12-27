// 기관·수급 표의 항목 이름 줄이 아래로 내려도 위에 남는지 (2026-12-27 사용자 요청).   node --test tests/test_table_sticky.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";

let chromium = null;
try { ({ chromium } = createRequire(import.meta.url)("playwright")); } catch { /* 브라우저가 없는 곳에서는 건너뛰어요 */ }

test("기관·수급 표 항목 이름 줄 고정", { skip: chromium ? false : "playwright 없음", timeout: 120000 }, async () => {
  const types = { html: "text/html", js: "text/javascript", json: "application/json" };
  const server = createServer((req, res) => {
    const path = decodeURIComponent(req.url.split("?")[0]);
    try { const body = readFileSync(new URL(`../docs${path}`, import.meta.url)); res.setHeader("content-type", `${types[path.split(".").pop()] || "text/plain"}; charset=utf-8`); res.end(body); }
    catch { res.statusCode = 404; res.end(); }
  });
  await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
  const browser = await chromium.launch();
  try {
    await Promise.all([[1600, 1000], [900, 1000], [390, 800]].map(async ([width, height]) => {
      const p = await browser.newPage({ viewport: { width, height } });
      await p.route(/^https?:\/\/(?!localhost)/, (r) => r.abort());
      await p.goto(`http://localhost:${server.address().port}/index.html`);
      await p.waitForSelector('[data-c="money"]', { state: "attached" });
      await p.evaluate(() => document.querySelector('[data-c="money"]').click());
      await p.waitForSelector("#mny .dt thead th", { state: "attached" });
      let seen = 0;
      for (const s of ["who", "pension", "flow", "hold"]) {
        await p.evaluate((s) => document.querySelector(`[data-msub="${s}"]`).click(), s);
        await p.waitForFunction(() => document.querySelector("#mny .dt thead th"));
        const r = await p.evaluate(async () => {
          const wait = () => new Promise((ok) => requestAnimationFrame(() => requestAnimationFrame(ok)));
          const g = document.getElementById("newsgrid"), own = getComputedStyle(g).overflowY !== "visible", sc = own ? g : document.scrollingElement, bad = []; let n = 0;
          for (const t of document.querySelectorAll("#mny .dt")) {
            if (!t.offsetParent || !t.tHead) continue;
            const edge = () => own ? g.getBoundingClientRect().top : document.querySelector(".mast").getBoundingClientRect().bottom;
            // 표 본문의 가운데가 위쪽 끝에 오게 내려요
            const b = t.tBodies[0].getBoundingClientRect(); sc.scrollTop += b.top + b.height / 2 - edge(); await wait();
            if (t.tBodies[0].getBoundingClientRect().top > edge()) continue; // 쪽 끝이라 더 못 내린 표
            const h = [...t.tHead.rows[0].cells].find((c) => c.offsetParent && c.textContent.trim()), a = h.getBoundingClientRect(); n++;
            const top = document.elementFromPoint(a.left + a.width / 2, a.top + a.height / 2);
            if (Math.abs(a.top - edge()) > 2 || !h.contains(top)) bad.push(`${h.textContent.trim()} 위치 ${a.top} / 기준 ${edge()}`);
          }
          return { n, bad };
        });
        assert.deepEqual(r.bad, [], `${width}px ${s}`); seen += r.n;
      }
      assert.ok(seen >= 6, `${width}px 에서 잰 표가 너무 적어요(${seen})`);
    }));
  } finally { await browser.close(); server.close(); }
});
