// 표 맞춤 통일 회귀 테스트: 칸 제목과 값이 같은 쪽인지, 글 왼쪽·짧은 표시 가운데·숫자 오른쪽인지.   node --test tests/test_table_align.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";

let chromium = null;
try { ({ chromium } = createRequire(import.meta.url)("playwright")); } catch { /* 브라우저가 없는 곳에서는 건너뛰어요 */ }

test("표 맞춤", { skip: chromium ? false : "playwright 없음", timeout: 120000 }, async () => {
  const types = { html: "text/html", js: "text/javascript", json: "application/json" };
  const vpf = { ok: true, pos: {} };
  const server = createServer((req, res) => {
    const path = decodeURIComponent(req.url.split("?")[0]);
    try {
      const body = path === "/api/vpf" ? JSON.stringify(vpf) : readFileSync(new URL(`../docs${path}`, import.meta.url));
      res.setHeader("content-type", `${path === "/api/vpf" ? "application/json" : types[path.split(".").pop()] || "text/plain"}; charset=utf-8`); res.end(body);
    } catch { res.statusCode = 404; res.end(); }
  });
  await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
  const browser = await chromium.launch();
  try {
    const p = await browser.newPage({ viewport: { width: 1600, height: 1000 } });
    const errors = []; p.on("pageerror", (e) => errors.push(e.message));
    await p.route(/^https?:\/\/(?!localhost)/, (r) => r.abort());
    await p.goto(`http://localhost:${server.address().port}/index.html`);
    await p.waitForSelector('[data-c="vinv"]', { state: "attached" });

    // 견본 표: 종류마다 맞춤, 합친 칸, 값 없는 칸, 나중에 바뀐 줄
    const al = (html) => p.evaluate((html) => new Promise((ok) => {
      const d = document.createElement("div"); d.innerHTML = html; document.body.append(d);
      setTimeout(() => { const v = [...d.querySelectorAll("tr")].map((r) => [...r.cells].map((c) => getComputedStyle(c).textAlign[0]).join("")); d.remove(); ok(v); }, 60);
    }), html);
    const B = '<span style="border:1px solid red">확대</span>';
    assert.deepEqual(await al(`<table class="nst"><thead><tr><th>#</th><th>이름</th><th>값</th><th class="r">상태</th><th class="r">설명</th><th class="r">아직</th><th>날짜</th></tr></thead><tbody>
      <tr><td>1</td><td>가</td><td>1,200원</td><td>${B}</td><td>천천히 늘어나는 중</td><td>-</td><td>2026-12-23</td></tr>
      <tr><td>2</td><td>3S</td><td class="r">-</td><td>${B}</td><td>글</td><td>아직</td><td>2026.12.24</td></tr></tbody></table>`), ["clrclrl", "clrclrl", "clrclrl"]);
    assert.deepEqual(await al(`<table class="nst"><thead><tr><th rowspan="2">구분</th><th colspan="2">매출</th></tr><tr><th>금액</th><th>비율</th></tr></thead><tbody>
      <tr><td rowspan="2">가</td><td>10억</td><td>5%</td></tr><tr><td>20억</td><td>7%</td></tr></tbody></table>`), ["lc", "rr", "lrr", "rr"]);

    // 실제 화면: 탭마다 보이는 표의 칸 제목과 값이 같은 쪽(자리로 견줘서 합친 칸도 맞게 셈)
    const check = (tab) => p.evaluate((tab) => {
      const bad = []; let n = 0; const a = (e) => getComputedStyle(e).textAlign.replace("start", "left").replace("-webkit-auto", "left");
      for (const t of document.querySelectorAll("table")) {
        if (!t.offsetParent || !t.tHead) continue; n++;
        const H = [...t.tHead.querySelectorAll("th")].filter((h) => h.colSpan === 1 && h.offsetParent).map((h) => [h, h.getBoundingClientRect()]);
        for (const r of [...t.tBodies].flatMap((b) => [...b.rows]).slice(0, 40)) for (const c of r.cells) {
          if (c.colSpan > 1 || !c.offsetParent) continue; const q = c.getBoundingClientRect(), h = H.find(([, x]) => Math.abs(x.left - q.left) < 1.5 && Math.abs(x.right - q.right) < 1.5);
          if (h && a(h[0]) !== a(c)) { bad.push(`${tab} [${h[0].textContent.trim()}] ${a(h[0])} ≠ ${a(c)} "${c.textContent.trim().slice(0, 20)}"`); break; }
        }
      }
      return { bad, n };
    }, tab);
    const tabs = await p.evaluate(() => [...new Set([...document.querySelectorAll("#side [data-c],#filters [data-c]")].map((e) => e.dataset.c))]);
    let total = 0; const bad = [];
    for (const c of tabs) {
      await p.evaluate((c) => document.querySelector(`[data-c="${c}"]`).click(), c); await p.waitForTimeout(500);
      await p.evaluate(() => document.querySelectorAll("details:not([open])").forEach((d) => { d.open = true; })); await p.waitForTimeout(120);
      const r = await check(c); total += r.n; bad.push(...r.bad);
    }
    assert.ok(total > 60, `표가 너무 적게 보여요: ${total}`); assert.deepEqual(bad, []);

    // 가상투자: 입력칸 숫자의 오른쪽 끝이 제목 끝과 같은 선, 값을 고친 뒤에도 유지
    await p.evaluate(() => document.querySelector('[data-c="vinv"]').click()); await p.waitForSelector(".vpt .vpin");
    const vp = () => p.evaluate(() => { const t = document.querySelector(".vpt"), th = t.tHead.rows[0].cells[1], i = t.querySelector("[data-vpq]"), g = document.createRange(); g.selectNodeContents(th);
      return { gap: Math.abs(g.getBoundingClientRect().right - (i.getBoundingClientRect().right - parseFloat(getComputedStyle(i).paddingRight) - 1)), al: [...i.closest("tr").cells].map((c) => getComputedStyle(c).textAlign[0]).join("") }; });
    let v = await vp(); assert.ok(v.gap < 1.5, `입력칸과 제목이 ${v.gap}px 어긋나요`); assert.match(v.al, /^[ls]r{7}$/);
    await p.evaluate(() => { for (const [k, n] of [["vpq", "10"], ["vpa", "1000"]]) { const i = document.querySelector(`.vpt [data-${k}]`); i.value = n; i.dispatchEvent(new Event("input", { bubbles: true })); } });
    await p.waitForTimeout(80); v = await vp(); assert.match(v.al, /^[ls]r{7}$/);
    // 휴대폰 폭에서도 입력칸 숫자와 제목이 같은 선
    await p.setViewportSize({ width: 390, height: 900 }); await p.waitForTimeout(200);
    v = await vp(); assert.ok(v.gap < 1.5, `휴대폰에서 입력칸과 제목이 ${v.gap}px 어긋나요`);
    assert.deepEqual(errors, []);
  } finally { await browser.close(); server.close(); }
});
