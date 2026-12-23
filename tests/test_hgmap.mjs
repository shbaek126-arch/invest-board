// 산업 순환 지도와 렌즈 설명 회귀 테스트: 지도 크기, 이름·점 겹침, 렌즈 이름과 기준이 어디서나 같은지.   node --test tests/test_hgmap.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";

let chromium = null;
try { ({ chromium } = createRequire(import.meta.url)("playwright")); } catch { /* 브라우저가 없는 곳에서는 건너뛰어요 */ }

const read = (p) => readFileSync(new URL(`../${p}`, import.meta.url), "utf8");
test("렌즈 기준이 수집기와 화면 설명에서 같음", () => {
  assert.equal((read("collector/hangyeol.py").match(/_chg >= 15\)/g) || []).length, 2);
  assert.equal((read("docs/index.html").match(/15% 이상 (늘면|높으면) 켜져요/g) || []).length, 2);
});

// 2026-12-23 자료(반도체 둘레 이름이 겹치던 날)
const V = [["우주·방산·조선", 5.5, 4.1, 3], ["AI·소프트웨어", 9.4, 9.2, 2], ["로봇·자동화", -1.5, 6.1, 2], ["통신·IT기기", 17.4, 4.2, 2], ["금융·핀테크·코인", 5.4, -0.6, 2], ["바이오·헬스케어", -20, -1.7, 2], ["반도체", 21.9, -3.8, 2],
  ["소비·유통·농식품", -10.6, -7.1, 2], ["자동차·모빌리티", -2, -0.5, 1], ["게임·콘텐츠·레저", -15.1, -5.7, 1], ["전력·원전·에너지", 4, -0.5, 0], ["소재·건설·산업재", -7.9, -1.3, 0], ["2차전지·전기차", -6.4, -2.4, 0]];
const K = ["주가", "리포트", "뉴스"];
const sectors = V.map(([name, y, m, n]) => ({ name, r: [0, m, 0, 0, y], rel: [0, m, 0, 0, y], phase: y >= 0 ? (m >= 0 ? "주도" : "쉬어 가는 주도") : m >= 0 ? "회복 시도" : "소외",
  rep: [1, 1], rep_chg: name === "로봇·자동화" ? null : 0, news_share: 1, news_chg: 0, lens: n === 2 ? ["주가", "뉴스"] : K.slice(0, n), say: "" }));

test("지도와 렌즈 화면", { skip: chromium ? false : "playwright 없음", timeout: 120000 }, async () => {
  const types = { html: "text/html", js: "text/javascript", json: "application/json" };
  const server = createServer((req, res) => {
    const path = decodeURIComponent(req.url.split("?")[0]);
    try {
      let body = readFileSync(new URL(`../docs${path}`, import.meta.url));
      if (path === "/hangyeol.json") body = JSON.stringify({ ...JSON.parse(body), sectors, sector_avg: [0, 0, 0, 0, 0] });
      res.setHeader("content-type", `${types[path.split(".").pop()] || "text/plain"}; charset=utf-8`); res.end(body);
    } catch { res.statusCode = 404; res.end(); }
  });
  await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
  const browser = await chromium.launch();
  try {
    for (const [width, height] of [[1920, 1000], [1280, 900], [390, 844]]) {
      const p = await browser.newPage({ viewport: { width, height } });
      const errors = []; p.on("pageerror", (e) => errors.push(e.message));
      await p.route(/^https?:\/\/(?!localhost)/, (r) => r.abort());
      await p.goto(`http://localhost:${server.address().port}/index.html`);
      await p.waitForSelector('[data-c="advisor"]', { state: "attached" });
      await p.evaluate(() => document.querySelector('[data-c="advisor"]').click());
      await p.waitForSelector(".hgmap", { state: "attached" }); await p.waitForTimeout(300);
      const r = await p.evaluate(() => {
        const m = document.querySelector(".hgmap"), q = m.getBoundingClientRect(), bb = (e) => { const b = e.getBBox(); return [b.x, b.y + 2, b.x + b.width, b.y + b.height - 2]; };
        const T = [...m.querySelectorAll("text")].map((e) => [e.textContent, bb(e)]), C = [...m.querySelectorAll(".hgdot circle[class]")].map((e) => [e.nextElementSibling.textContent, [+e.getAttribute("cx") - 5, +e.getAttribute("cy") - 5, +e.getAttribute("cx") + 5, +e.getAttribute("cy") + 5]]);
        const hit = (a, b) => Math.min(a[2], b[2]) - Math.max(a[0], b[0]) > 1 && Math.min(a[3], b[3]) - Math.max(a[1], b[1]) > 1, bad = [], vb = m.viewBox.baseVal;
        T.forEach(([t, b], i) => { if (b[0] < 0 || b[2] > vb.width || b[1] < 0 || b[3] > vb.height) bad.push("밖 " + t); T.slice(i + 1).forEach(([u, c]) => hit(b, c) && bad.push(t + " × " + u)); C.forEach(([u, c]) => hit(b, c) && bad.push(t + " × 점 " + u)); });
        const row = (n) => [...document.querySelectorAll(".hgt td.lens")].find((e) => e.closest("tr").cells[0].textContent.startsWith(n)).innerText.replace(/\s+/g, " ").trim();
        return { w: q.width, h: q.height, bad, dots: C.length, help: document.querySelectorAll(".lns").length, names: [...document.querySelectorAll(".lns")].map((e) => [...e.querySelectorAll(".lnsn dt")].map((x) => x.textContent).join()), full: row("우주"), na: row("로봇"), none: row("전력"), over: document.documentElement.scrollWidth - innerWidth };
      });
      assert.ok(r.w <= 601 && r.h <= 420, `${width}: 지도 ${r.w}x${r.h}`);
      assert.deepEqual(r.bad, [], `${width}: 겹침`);
      assert.equal(r.dots, V.length);
      assert.deepEqual(r.names, Array(2).fill("세 렌즈,두 렌즈,한 렌즈,렌즈 없음"));
      assert.deepEqual([r.full, r.na, r.none], ["●●● 세 렌즈", "●–● 두 렌즈", "○○○ 렌즈 없음"]);
      assert.ok(r.over <= 1, `${width}: 가로로 넘침 ${r.over}`);
      assert.deepEqual(errors, []);
      await p.close();
    }
  } finally { await browser.close(); server.close(); }
});
