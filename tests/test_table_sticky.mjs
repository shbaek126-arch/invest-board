// 보드의 모든 표에서 항목 이름 줄이 아래로 내려도 위에 남는지 (2026-12-27 사용자 요청).   node --test tests/test_table_sticky.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";

let chromium = null;
try { ({ chromium } = createRequire(import.meta.url)("playwright")); } catch { /* 브라우저가 없는 곳에서는 건너뛰어요 */ }

const TABS = "advisor gauge events industry trade money theme crypto xrp track own profile discover review".split(" ");
test("모든 표의 항목 이름 줄 고정", { skip: chromium ? false : "playwright 없음", timeout: 170000 }, async () => {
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
      // 이름 줄(thead)만 있으면 새로 만든 표도, 옆으로 미는 칸 안의 표도 고정돼요. 자료와 상관없이 늘 재는 견본이에요
      const probe = (wrap, w) => p.evaluate(async ([wrap, w]) => {
        const g = document.getElementById("newsgrid"), own = getComputedStyle(g).overflowY !== "visible", sc = own ? g : document.scrollingElement, d = document.createElement("div");
        d.innerHTML = `<div style="${wrap}"><table class="dt nst" style="min-width:${w}px"><thead><tr><th rowspan="2">가</th><th>나</th></tr><tr><th>다</th></tr></thead><tbody>${"<tr><td>1</td><td>2</td></tr>".repeat(90)}</tbody></table></div>`;
        g.append(d); await new Promise((ok) => setTimeout(ok, 150));
        const edge = () => own ? g.getBoundingClientRect().top : document.querySelector(".mast").getBoundingClientRect().bottom, t = d.querySelector("table");
        sc.scrollTop += t.tBodies[0].getBoundingClientRect().top + 900 - edge(); await new Promise((ok) => setTimeout(ok, 150));
        const [a, b] = [...t.tHead.rows].map((r) => r.cells[r.cells.length - 1].getBoundingClientRect()), out = { off: a.top - edge(), second: b.top - a.bottom, cls: t.className };
        d.remove(); return out;
      }, [wrap, w]);
      for (const [wrap, w, cls] of [["", 100, "pin"], ["overflow-x:auto", 100, "pin"], ["overflow-x:auto", 3000, "pinx"]]) {
        const r = await probe(wrap, w); assert.ok(Math.abs(r.off) <= 2 && Math.abs(r.second) <= 2 && r.cls.split(" ").includes(cls), `${width}px 견본 ${wrap} ${w} ${JSON.stringify(r)}`);
      }
      let seen = 0;
      for (const c of TABS) {
        await p.evaluate((c) => document.querySelector(`[data-c="${c}"]`).click(), c); await p.waitForTimeout(700);
        const r = await p.evaluate(async () => {
          const wait = () => new Promise((ok) => requestAnimationFrame(() => requestAnimationFrame(() => requestAnimationFrame(ok))));
          const g = document.getElementById("newsgrid"), own = getComputedStyle(g).overflowY !== "visible", sc = own ? g : document.scrollingElement, nb = document.getElementById("nowbar"), bad = []; let n = 0;
          const edge = () => own ? g.getBoundingClientRect().top : document.querySelector(".mast").getBoundingClientRect().bottom;
          for (const t of g.querySelectorAll("table")) {
            // 자체 높이가 있는 칸(지분구조 목록)은 칸 안에서 고정되므로 여기서는 재지 않아요
            if (!t.offsetParent || t.closest("details:not([open])") || !t.tHead || !t.tBodies[0] || t.parentElement === g || t.closest(".otw")) continue;
            // 좁은 화면에서 카드로 풀린 표는 값마다 이름이 붙어 있어 이름 줄을 고정하지 않아요. 대신 이름이 빠진 칸이 없는지 봐요
            if (t.classList.contains("fcard")) { const L = [...t.tHead.rows[0].cells], r = t.tBodies[0].rows[0]; if ([...r.cells].some((c, i) => i && L[i].textContent.trim() && !c.dataset.l)) bad.push(`${t.className} 카드에 칸 이름 없음`); continue; }
            const h = [...t.tHead.rows[0].cells].find((c) => c.offsetWidth > 3 && c.textContent.trim()); if (!h) continue;
            const b = t.tBodies[0].getBoundingClientRect(); sc.scrollTop += b.top + b.height / 2 - edge(); await wait();
            const q = t.tBodies[0].getBoundingClientRect(); if (q.top > edge() || q.bottom < edge() + t.tHead.offsetHeight + 45) continue; // 쪽 끝이거나 짧은 표
            const a = t.tHead.getBoundingClientRect(), x = h.getBoundingClientRect(), nav = t.closest(".cry")?.querySelector(".cynav"); n++;
            const want = edge() + (nb.hidden ? 0 : nb.firstElementChild.offsetHeight) + (nav ? Math.max(0, nav.offsetHeight - (own ? 0 : edge())) : 0);
            const top = document.elementFromPoint(Math.min(innerWidth - 4, x.left + Math.min(12, x.width / 2)), x.top + x.height / 2);
            if (x.top - want > 3 + Math.max(0, a.height - x.height) || want - x.top > 3 || !h.contains(top)) bad.push(`${t.className} [${h.textContent.trim()}] 위치 ${x.top} / 기준 ${want} / 위에 있는 것 ${top && top.outerHTML.slice(0, 80)}`);
          }
          return { n, bad };
        });
        assert.deepEqual(r.bad, [], `${width}px ${c}`); seen += r.n;
      }
      assert.ok(seen >= 3, `${width}px 에서 잰 표가 너무 적어요(${seen})`);
    }));
  } finally { await browser.close(); server.close(); }
});
