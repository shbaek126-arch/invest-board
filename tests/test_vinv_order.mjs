// 모의투자 표의 ▲▼ 순서 바꾸기 회귀 테스트.   node --test tests/test_vinv_order.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";

let chromium = null;
try { ({ chromium } = createRequire(import.meta.url)("playwright")); } catch { /* 브라우저가 없는 곳에서는 건너뛰어요 */ }

test("모의투자 순서 바꾸기", { skip: chromium ? false : "playwright 없음", timeout: 120000 }, async () => {
  const types = { html: "text/html", js: "text/javascript", json: "application/json" };
  const mk = (id, name, type) => ({ id, name, type, since: "2026-12-01", q_ko: [name], q_en: [] });
  let track = { start: "2026-12-01", current: [mk("196170", "알테오젠", "kr"), mk("140410", "메지온", "kr"), mk("PLUG", "플러그 파워", "us"), mk("XRP", "XRP", "coin")], past: [] };
  const vpf = { ok: true, pos: { 196170: { lots: [{ n: "계좌 1", q: 1, a: 1000 }, { n: "계좌 2", q: 2, a: 2000 }] }, 140410: { q: 3, a: 3000 } } };
  const posts = []; let fail = false;
  const server = createServer((req, res) => {
    const path = decodeURIComponent(req.url.split("?")[0]);
    const send = (o) => { res.setHeader("content-type", "application/json; charset=utf-8"); res.end(JSON.stringify(o)); };
    if (path === "/api/track" && req.method === "POST") {
      let b = ""; req.on("data", (x) => { b += x; }); req.on("end", () => { if (fail) { res.statusCode = 500; return send({ error: "시험 실패" }); } track = JSON.parse(b); posts.push(track); send({ ok: true }); }); return;
    }
    if (path === "/api/track") return send(track);
    if (path === "/api/vpf") return send(vpf);
    if (path === "/api/me") return send({ id: "t" });
    try { const b = readFileSync(new URL(`../docs${path}`, import.meta.url)); res.setHeader("content-type", `${types[path.split(".").pop()] || "text/plain"}; charset=utf-8`); res.end(b); } catch { res.statusCode = 404; res.end(); }
  });
  await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
  const browser = await chromium.launch();
  try {
    const p = await browser.newPage({ viewport: { width: 1500, height: 1000 } });
    const errors = []; p.on("pageerror", (e) => errors.push(e.message));
    await p.route(/^https?:\/\/(?!localhost)/, (r) => r.abort());
    await p.goto(`http://localhost:${server.address().port}/index.html`);
    await p.waitForSelector('[data-c="vinv"]', { state: "attached" });
    await p.evaluate(() => document.querySelector("dialog[open]")?.close());
    await p.evaluate(() => document.querySelector('[data-c="vinv"]').click());
    await p.waitForSelector(".vpt .vpmv");
    const order = () => p.evaluate(() => [...document.querySelectorAll('.vpt .vpmv [data-d="1"]')].map((b) => b.dataset.wmv));
    const move = (id, d) => p.click(`.vpt [data-wmv="${id}"][data-d="${d}"]`);
    const msg = (re) => p.waitForFunction((s) => new RegExp(s).test(document.getElementById("vpomsg").textContent), re);
    assert.deepEqual(await order(), ["196170", "140410", "PLUG", "XRP"]);
    assert.deepEqual(await p.evaluate(() => [...document.querySelectorAll(".vpmv button:disabled")].map((b) => b.dataset.wmv + b.dataset.d)), ["196170-1", "XRP1"]);

    // 저장하지 않은 입력은 그대로, 계좌 줄과 합계 줄은 종목을 따라 움직여요
    await p.fill('[data-vpq="140410|0"]', "77");
    await move("196170", 1);
    assert.deepEqual(await order(), ["140410", "196170", "PLUG", "XRP"]);
    assert.equal(await p.inputValue('[data-vpq="140410|0"]'), "77");
    assert.deepEqual(await p.evaluate(() => [...document.querySelectorAll(".vpt tbody tr")].slice(0, 5).map((r) => r.dataset.vprow || r.dataset.vpsub || r.className)), ["140410|0", "vphead", "196170|0", "196170|1", "196170"]);
    await move("196170", 1); await msg("저장했어요");
    assert.equal(posts.length, 1, "빠르게 두 번 눌러도 저장은 한 번");
    assert.deepEqual(posts[0].current.map((c) => c.id), ["140410", "PLUG", "196170", "XRP"]);
    assert.ok(!JSON.stringify(posts).includes("77"), "수량은 순서와 함께 보내지 않아요");

    // 칸 제목으로 정렬해 둔 채 옮기면 정렬을 풀어요
    await p.click(".vpt thead th:first-child .srtx"); await move("XRP", -1);
    assert.deepEqual(await order(), ["140410", "PLUG", "XRP", "196170"]);
    assert.equal(await p.getAttribute(".vpt thead th", "aria-sort"), "none");
    await msg("저장했어요");

    // 저장에 실패하면 알려요
    fail = true; await move("XRP", -1); await msg("저장 실패"); fail = false;

    // 화살표가 이름·입력칸과 겹치지 않고, 좁은 화면에서도 누를 수 있어요
    for (const w of [1500, 390, 360]) {
      await p.setViewportSize({ width: w, height: 900 }); await p.waitForTimeout(250);
      const bad = await p.evaluate(() => [...document.querySelectorAll(".vpmv")].filter((m) => { const a = m.getBoundingClientRect(), t = m.parentElement.getBoundingClientRect(), n = m.parentElement.querySelector("b").getBoundingClientRect(); return a.width < 20 || (a.right > n.left && a.top < n.bottom - 1) || a.top < t.top - 1 || a.bottom > t.bottom + 1; }).length);
      assert.equal(bad, 0, `${w}px 에서 화살표가 겹쳐요`);
      const off = await p.evaluate(() => { const t = document.querySelector(".vpt"), h = t.tHead.rows[0].cells, r = t.querySelector("[data-vprow]").cells; return [1, 2].map((i) => Math.abs(h[i].getBoundingClientRect().right - r[i].getBoundingClientRect().right)); });
      assert.ok(off.every((x) => x < 1.5), `${w}px 에서 칸 제목과 값이 어긋나요: ${off}`);
      if (w < 760) {
        // 좁은 화면에서는 화살표가 표를 옆으로 더 밀어내지 않아요
        const [a, b] = await p.evaluate(() => { const e = document.querySelector(".vpwrap"), M = [...document.querySelectorAll(".vpmv")], x = e.scrollWidth; M.forEach((m) => { m.style.display = "none"; }); const y = e.scrollWidth; M.forEach((m) => { m.style.display = ""; }); return [x, y]; });
        assert.ok(a <= b + 1, `${w}px 에서 표가 ${a - b}px 넓어졌어요`);
      }
      if (process.env.SHOT) { await p.evaluate(() => document.querySelector(".vpwrap").scrollIntoView({ block: "center" })); await p.screenshot({ path: `${process.env.SHOT}/${w}.png` }); }
    }
    assert.deepEqual(errors, []);
  } finally { await browser.close(); server.close(); }
});
